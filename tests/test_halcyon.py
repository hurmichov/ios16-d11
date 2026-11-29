import plistlib
import zipfile

import pytest

from halcyon import cli
import struct

from halcyon.modules import bootmon, build, compat, devicetree, img4, kernelcache, panic
from halcyon.modules.device import detect
from halcyon.modules.firmware import IPSW
from halcyon.modules.safety import Guard, SafetyError, require_ipsw_matches, require_target
from halcyon.modules.transport import Result, Transport


def make_dt(extra_child: str | None = None, compat_str: bytes = b"wlan-pcie,bcm4355") -> bytes:
    root = devicetree.DTNode({"name": b"device-tree\0"})
    arm = devicetree.DTNode({"name": b"arm-io\0"})
    arm.children.append(devicetree.DTNode({"name": b"wlan\0", "compatible": compat_str + b"\0"}))
    root.children.append(arm)
    if extra_child:
        root.children.append(devicetree.DTNode({"name": extra_child.encode() + b"\0"}))
    return devicetree.serialize(root)


def make_ipsw(path, version, product, board, cpid, dt: bytes, kernel_payload: bytes = b"\0Darwin Kernel Version 21.6.0: test\0"):
    manifest = {
        "ProductVersion": version, "ProductBuildVersion": "TEST",
        "SupportedProductTypes": [product],
        "BuildIdentities": [{
            "ApChipID": hex(cpid), "ApBoardID": "0x0A",
            "Info": {"DeviceClass": board, "Variant": "Customer Erase Install (IPSW)"},
            "Manifest": {
                "KernelCache": {"Info": {"Path": "kernelcache.release.test"}},
                "DeviceTree": {"Info": {"Path": f"Firmware/all_flash/DeviceTree.{board}.im4p"}},
                "SEP": {"Info": {"Path": f"Firmware/all_flash/sep-firmware.{board}.RELEASE.im4p"}},
            },
        }],
    }
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("BuildManifest.plist", plistlib.dumps(manifest))
        z.writestr("kernelcache.release.test", img4.build_im4p("krnl", "KernelCache", kernel_payload))
        z.writestr(f"Firmware/all_flash/DeviceTree.{board}.im4p", img4.build_im4p("dtre", "DeviceTree", dt))
        z.writestr(f"Firmware/all_flash/sep-firmware.{board}.RELEASE.im4p", img4.build_im4p("sepi", "sepos", b"x" * 300))
    return path


@pytest.fixture
def ipsws(tmp_path):
    t = make_ipsw(tmp_path / "t.ipsw", "15.8.3", "iPhone9,2", "d11ap", 0x8010, make_dt())
    d = make_ipsw(tmp_path / "d.ipsw", "16.7.10", "iPad7,11", "j171ap", 0x8010,
                  make_dt("aop", b"wlan-pcie,bcm4355c0"), b"\0Darwin Kernel Version 22.6.0: test\0")
    return t, d


def test_im4p_roundtrip():
    payload = b"complzss" + b"\0" * 400
    im = img4.parse_im4p(img4.build_im4p("krnl", "KernelCache", payload))
    assert (im.fourcc, im.description, im.payload_kind) == ("krnl", "KernelCache", "lzss")


def test_devicetree_roundtrip_and_diff():
    a, b = devicetree.parse(make_dt()), devicetree.parse(make_dt("aop", b"x"))
    assert devicetree.serialize(a) == make_dt()
    d = devicetree.diff(a, b)
    assert d.only_b == ["device-tree/aop"]
    assert d.compatible_changed[0][0] == "device-tree/arm-io/wlan"


def test_compat(ipsws):
    t, d = ipsws
    with IPSW(t) as ti, IPSW(d) as di:
        rep = compat.analyze(ti, di, "d11ap", "j171ap")
    assert "21.6.0" in rep.xnu_target and "22.6.0" in rep.xnu_donor
    assert rep.dt_diff.only_b == ["device-tree/aop"]
    assert "| KernelCache |" in rep.to_markdown()


def fake_transport(irec: str = "", info: str = "", udid: str = ""):
    def run(argv, timeout):
        return {"idevice_id": Result(0, udid, ""), "ideviceinfo": Result(0 if info else 1, info, ""),
                "irecovery": Result(0 if irec else 1, irec, "")}[argv[0]]
    return Transport(run)


def test_detect_dfu_target():
    st = detect(fake_transport(irec="CPID: 0x8010\nBDID: 0x0a\nECID: 0x1234\nMODE: DFU\nPRODUCT: iPhone9,2\nMODEL: d11ap\n"))
    assert st.mode == "dfu" and st.is_target and st.spec.board_config == "d11ap"


def test_detect_wrong_device_refused():
    st = detect(fake_transport(udid="abc\n", info="ProductType: iPhone10,2\nHardwareModel: D21AP\nProductVersion: 16.7\n"))
    assert st.mode == "normal" and not st.is_target
    with pytest.raises(SafetyError):
        require_target(st)


def test_ipsw_mismatch_refused(ipsws):
    st = detect(fake_transport(irec="CPID: 0x8010\nBDID: 0x0a\nMODE: Recovery\nPRODUCT: iPhone9,2\n"))
    with IPSW(ipsws[1]) as donor, pytest.raises(SafetyError):
        require_ipsw_matches(st, donor)
    with IPSW(ipsws[0]) as ok:
        require_ipsw_matches(st, ok)


def test_guard():
    assert Guard().require_write("x") is False
    with pytest.raises(SafetyError):
        Guard(dry_run=False).require_write("x")
    assert Guard(dry_run=False, confirmed=True).require_write("x")


def test_bootmon():
    log = ["iBoot for d11, Copyright", "Darwin Kernel Version 22.6.0", "AppleSEPManager: boot failed",
           "panic(cpu 0 caller 0xfffffff0): SEP Panic", "launchd[1]: never"]
    s = bootmon.analyze(log)
    assert s.counts["sep"] == 1
    assert s.first_fatal.category == "sep-panic"
    assert s.furthest_stage == "launchd"
    s2 = bootmon.analyze(["Darwin Kernel Version 22", "panic(cpu 1 caller 0x1): Kernel data abort"])
    assert s2.first_fatal.category == "panic" and "FAIL" in s2.verdict()


def make_kernelcache(entries, prelink, kver=b"Darwin Kernel Version 22.6.0: T8010", bare_dict=False):
    """entries: list[(bundle_id, vmaddr)]; prelink: list[(bundle_id, version, [matches])].
    bare_dict=True emits __PRELINK_INFO as a prolog-less <dict> like real kernelcaches."""
    import plistlib
    # build load commands
    lcs = []
    for bid, vmaddr in entries:
        name = bid.encode() + b"\0"
        entry_id_off = 32  # offset of entry_id string from start of the load command
        body = struct.pack("<QQII", vmaddr, 0, entry_id_off, 0) + name
        cmdsize = (8 + len(body) + 7) & ~7
        body += b"\0" * (cmdsize - 8 - len(body))
        lcs.append(struct.pack("<II", kernelcache.LC_FILESET_ENTRY, cmdsize) + body)
    # __PRELINK_INFO segment with one __info section
    pd = {"_PrelinkInfoDictionary": [
        {"CFBundleIdentifier": b, "CFBundleVersion": v,
         "IOKitPersonalities": {"p": {"IOProviderClass": m[0]}} if m else {}}
        for b, v, m in prelink]}
    plist = plistlib.dumps(pd)
    if bare_dict:  # strip <?xml>/<plist> wrapper, keep only <dict>...</dict>
        a = plist.find(b"<dict")
        b = plist.rfind(b"</dict>") + 7
        plist = plist[a:b]
    # layout: header(32) + loadcmds + plist
    seg_size = 72 + 80
    # placeholder; fix section offset after we know total
    def build(section_off):
        sect = struct.pack("<16s16sQQIIIIIIII", b"__info", b"__PRELINK_INFO",
                           0, len(plist), section_off, 0, 0, 0, 0, 0, 0, 0)
        seg = struct.pack("<II16sQQQQiiII", kernelcache.LC_SEGMENT_64, seg_size, b"__PRELINK_INFO",
                          0, 0, 0, 0, 3, 3, 1, 0) + sect
        cmds = b"".join(lcs) + seg
        ncmds = len(entries) + 1
        hdr = struct.pack("<IIIIIIII", kernelcache.MH_MAGIC_64, 0x0100000C, 0,
                          kernelcache.MH_FILESET, ncmds, len(cmds), 0, 0)
        return hdr, cmds
    hdr, cmds = build(0)
    section_off = len(hdr) + len(cmds)
    hdr, cmds = build(section_off)
    return hdr + cmds + plist + b"\0" + kver + b"\0"


def test_kernelcache_inventory():
    data = make_kernelcache(
        [("com.apple.kernel", 0xfffffff007004000),
         ("com.apple.driver.AppleMultitouchSPI", 0xfffffff008000000),
         ("com.apple.driver.AppleCS42L71Audio", 0xfffffff008100000)],
        [("com.apple.driver.AppleMultitouchSPI", "1.0", ["AppleMultitouchSPIController"]),
         ("com.apple.driver.AppleCS42L71Audio", "2.0", ["AppleARMPlatformDevice"])])
    kc = kernelcache.parse(data, "kc15")
    ids = kc.by_id()
    assert kc.is_fileset and len(kc.kexts) == 3
    assert ids["com.apple.driver.AppleMultitouchSPI"].vmaddr == 0xfffffff008000000
    assert ids["com.apple.driver.AppleMultitouchSPI"].version == "1.0"
    assert ids["com.apple.driver.AppleMultitouchSPI"].matches == ["AppleMultitouchSPIController"]
    assert kc.kernel_version.startswith("Darwin")


def test_kernelcache_bare_dict_prelink():
    # MH_EXECUTE-style prelink kernelcache with a prolog-less <dict> __info (like real ones)
    data = make_kernelcache(
        [], [("com.apple.driver.AppleMultitouchSPI", "1.0", ["AppleMultitouchSPIController"]),
             ("com.apple.driver.AppleCS42L71Audio", "2.0", [])],
        bare_dict=True)
    kc = kernelcache.parse(data, "kc")
    ids = kc.by_id()
    assert len(kc.kexts) == 2
    assert ids["com.apple.driver.AppleMultitouchSPI"].matches == ["AppleMultitouchSPIController"]


def make_prelink_kc(bundle_id, kext_bytes, load_addr=0xfffffff008800000):
    import plistlib
    pd = {"_PrelinkInfoDictionary": [{
        "CFBundleIdentifier": bundle_id,
        "_PrelinkExecutableLoadAddr": load_addr,
        "_PrelinkExecutableSize": len(kext_bytes)}]}
    plist = plistlib.dumps(pd)
    hdr_lcs = 32 + 72 + 152
    plist_off = hdr_lcs
    kext_off = hdr_lcs + len(plist)
    seg_pt = struct.pack("<II16sQQQQiiII", kernelcache.LC_SEGMENT_64, 72, b"__PRELINK_TEXT",
                         load_addr, len(kext_bytes), kext_off, len(kext_bytes), 5, 5, 0, 0)
    sect = struct.pack("<16s16sQQIIIIIIII", b"__info", b"__PRELINK_INFO",
                       0, len(plist), plist_off, 0, 0, 0, 0, 0, 0, 0)
    seg_pi = struct.pack("<II16sQQQQiiII", kernelcache.LC_SEGMENT_64, 152, b"__PRELINK_INFO",
                         0, 0, 0, 0, 3, 3, 1, 0) + sect
    hdr = struct.pack("<IIIIIIII", kernelcache.MH_MAGIC_64, 0x0100000C, 0, 0x2, 2,
                      len(seg_pt) + len(seg_pi), 0, 0)
    return hdr + seg_pt + seg_pi + plist + kext_bytes


def make_macho_with_symtab(syms):
    """syms: list[(name, n_type)]. Builds MH_EXECUTE with one LC_SYMTAB."""
    strtab = b"\0"
    offs = []
    for name, _t in syms:
        offs.append(len(strtab))
        strtab += name.encode() + b"\0"
    hdr_lcs = 32 + 24
    stroff = hdr_lcs
    symoff = stroff + len(strtab)
    nl = b"".join(struct.pack("<IBBHQ", offs[i], syms[i][1], 1, 0, 0x1000 + i)
                  for i in range(len(syms)))
    symtab = struct.pack("<IIIIII", kernelcache.LC_SYMTAB, 24, symoff, len(syms), stroff, len(strtab))
    hdr = struct.pack("<IIIIIIII", kernelcache.MH_MAGIC_64, 0x0100000C, 0, 0x2, 1, len(symtab), 0, 0)
    return hdr + symtab + strtab + nl


def test_kext_extract():
    from halcyon.modules import relink
    kext = b"\xcf\xfa\xed\xfe" + b"\x07\x00\x00\x01" + b"PINOT" + b"\x00" * 100
    kc_bytes = make_prelink_kc("com.apple.driver.ApplePinotLCD", kext)
    img = relink.extract_kext(kc_bytes, "com.apple.driver.ApplePinotLCD")
    assert img is not None and img.is_macho
    assert img.data[:4] == b"\xcf\xfa\xed\xfe" and b"PINOT" in img.data
    assert relink.extract_kext(kc_bytes, "com.apple.driver.Nope") is None


def build_kext_with_imports(undef_names, abs_off):
    strtab = b"\0"
    offs = []
    for n in undef_names:
        offs.append(len(strtab))
        strtab += n.encode() + b"\0"
    hdr_lcs = 32 + 24
    stroff = abs_off + hdr_lcs
    symoff = stroff + len(strtab)
    nl = b"".join(struct.pack("<IBBHQ", offs[i], 0x00, 0, 0, 0) for i in range(len(undef_names)))
    symtab = struct.pack("<IIIIII", kernelcache.LC_SYMTAB, 24, symoff, len(undef_names), stroff, len(strtab))
    hdr = struct.pack("<IIIIIIII", kernelcache.MH_MAGIC_64, 0x0100000C, 0, 0x0b, 1, len(symtab), 0, 0)
    return hdr + symtab + strtab + nl


def test_kext_resolve_B_and_C():
    from halcyon.modules import relink
    la = 0xfffffff008800000
    # kext length is independent of abs_off; compute once then place
    klen = len(build_kext_with_imports(["_IOLog", "_gone_sym"], 0))
    import plistlib
    pd = {"_PrelinkInfoDictionary": [{"CFBundleIdentifier": "com.apple.driver.K",
                                      "_PrelinkExecutableLoadAddr": la, "_PrelinkExecutableSize": klen}]}
    plist = plistlib.dumps(pd)
    kext_off = 32 + 72 + 152 + len(plist)
    kext = build_kext_with_imports(["_IOLog", "_gone_sym"], kext_off)
    seg_pt = struct.pack("<II16sQQQQiiII", kernelcache.LC_SEGMENT_64, 72, b"__PRELINK_TEXT",
                         la, klen, kext_off, klen, 5, 5, 0, 0)
    sect = struct.pack("<16s16sQQIIIIIIII", b"__info", b"__PRELINK_INFO", 0, len(plist),
                       32 + 72 + 152, 0, 0, 0, 0, 0, 0, 0)
    seg_pi = struct.pack("<II16sQQQQiiII", kernelcache.LC_SEGMENT_64, 152, b"__PRELINK_INFO",
                         0, 0, 0, 0, 3, 3, 1, 0) + sect
    hdr = struct.pack("<IIIIIIII", kernelcache.MH_MAGIC_64, 0x0100000C, 0, 0x2, 2,
                      len(seg_pt) + len(seg_pi), 0, 0)
    kc15 = hdr + seg_pt + seg_pi + plist + kext
    # kernel16 defines _IOLog but NOT _gone_sym -> category C (missing _gone_sym)
    kc16_present = make_macho_with_symtab([("_IOLog", 0x0e | 0x01)])
    r = relink.resolve(kc15, kc16_present, ["com.apple.driver.K"])[0]
    assert r.imports == 2 and r.missing == ["_gone_sym"] and r.category == "C"
    # kernel16 defines both -> category B
    kc16_all = make_macho_with_symtab([("_IOLog", 0x0e | 0x01), ("_gone_sym", 0x0e | 0x01)])
    r2 = relink.resolve(kc15, kc16_all, ["com.apple.driver.K"])[0]
    assert r2.missing == [] and r2.category == "B"


def test_symtab_counts():
    N_SECT, N_UNDF = 0x0e | 0x01, 0x00  # defined+ext, undefined
    m = make_macho_with_symtab([("_IOLog", N_SECT), ("_kmod_info", N_SECT), ("_undef_sym", N_UNDF)])
    c = kernelcache.symtab_counts(m)
    assert c["nsyms"] == 3 and c["defined"] == 2 and c["undefined"] == 1


def test_kernelcache_idref_dedup():
    # Apple dedups repeated keys/values with ID/IDREF; plistlib can't, we must.
    xml = (b'<dict><key>_PrelinkInfoDictionary</key><array>'
           b'<dict><key ID="1">CFBundleIdentifier</key><string>com.apple.a</string>'
           b'<key ID="2">CFBundleVersion</key><string>1.0</string></dict>'
           b'<dict><key IDREF="1"/><string>com.apple.b</string>'
           b'<key IDREF="2"/><string>2.0</string></dict>'
           b'</array></dict>\x00\x00')
    info = kernelcache._load_prelink_plist(xml)
    pid = info["_PrelinkInfoDictionary"]
    assert [e["CFBundleIdentifier"] for e in pid] == ["com.apple.a", "com.apple.b"]
    assert pid[1]["CFBundleVersion"] == "2.0"  # resolved via IDREF


def test_kernelcache_via_im4p_and_diff():
    kc15 = make_kernelcache(
        [("com.apple.kernel", 1), ("com.apple.driver.AppleMultitouchSPI", 2),
         ("com.apple.driver.AppleCS42L71Audio", 3)], [])
    kc16 = make_kernelcache(
        [("com.apple.kernel", 1), ("com.apple.driver.AppleMultitouchSPI", 2),
         ("com.apple.driver.AppleNewThing16", 9)], [])
    # wrap kc15 in an IM4P to exercise the IPSW path (uncompressed macho payload)
    wrapped = img4.build_im4p("krnl", "KernelCache", kc15)
    a = kernelcache.parse(wrapped, "kc15.im4p")
    b = kernelcache.parse(kc16, "kc16")
    d = kernelcache.diff(a, b)
    only_a_ids = [k.bundle_id for k in d.only_a]
    only_b_ids = [k.bundle_id for k in d.only_b]
    assert "com.apple.driver.AppleCS42L71Audio" in only_a_ids
    assert "com.apple.driver.AppleNewThing16" in only_b_ids
    assert "com.apple.driver.AppleMultitouchSPI" in d.common
    assert "AppleCS42L71Audio" in d.to_markdown()


def make_macho_seg(segname, payload, vmaddr=0xfffffff007000000):
    seg = struct.pack("<II16sQQQQiiII", kernelcache.LC_SEGMENT_64, 72, segname.encode(),
                      vmaddr, len(payload), 32 + 72, len(payload), 5, 5, 0, 0)
    hdr = struct.pack("<IIIIIIII", kernelcache.MH_MAGIC_64, 0x0100000C, 0, 0x2, 1, len(seg), 0, 0)
    return hdr + seg + payload


def test_patchfinder_find_and_patch():
    from halcyon.modules import patchfinder
    body = b"\x00\x11\xaa\xbb\x5f\xccHERE\x22\x33"
    macho = make_macho_seg("__TEXT_EXEC", body)
    hits = patchfinder.find(macho, "aa bb ?? cc", "__TEXT_EXEC")
    assert len(hits) == 1 and hits[0]["vmaddr"] == 0xfffffff007000000 + 2
    out, log = patchfinder.apply(macho, [
        {"name": "demo", "find": "aa bb ?? cc", "replace": "01 02 ?? 04", "segment": "__TEXT_EXEC"}])
    i = out.index(b"\x01\x02")
    assert out[i:i + 4] == b"\x01\x02\x5f\x04"  # wildcard byte 0x5f preserved
    assert len(log) == 1


def test_patchfinder_refuses_ambiguous():
    from halcyon.modules import patchfinder
    macho = make_macho_seg("__TEXT_EXEC", b"\xaa\xbb\xaa\xbb")
    import pytest as _pt
    with _pt.raises(patchfinder.PatchError):
        patchfinder.apply(macho, [{"find": "aa bb", "replace": "00 00"}])


def test_trustcache_build_parse():
    from halcyon.modules import trustcache
    h1 = bytes(range(20))
    h2 = bytes(range(20, 40))
    blob = trustcache.build([h2, h1, h2], uuid=b"\x00" * 16)  # dupes + unsorted
    info = trustcache.parse(blob)
    assert info["version"] == 1 and len(info["entries"]) == 2
    assert info["entries"] == [h1.hex(), h2.hex()]  # deduped + sorted


def test_trustcache_cdhash_from_signature():
    import hashlib
    from halcyon.modules import trustcache
    # build a CodeDirectory blob (SHA-256 at offset 37), wrap in an embedded signature
    cd = bytearray(struct.pack(">II", trustcache.CSMAGIC_CODEDIRECTORY, 0))
    cd += b"\x00" * 60
    cd[37] = trustcache.CS_HASHTYPE_SHA256
    struct.pack_into(">I", cd, 4, len(cd))
    cd = bytes(cd)
    sb = struct.pack(">III", trustcache.CSMAGIC_EMBEDDED_SIGNATURE, 0, 1)
    sb += struct.pack(">II", 0, len(sb) + 8)  # one blob: (type, offset)
    sb += cd
    sb = struct.pack(">I", trustcache.CSMAGIC_EMBEDDED_SIGNATURE) + sb[4:]
    # minimal Mach-O with LC_CODE_SIGNATURE pointing at sb
    sig_off = 32 + 16
    lc = struct.pack("<IIII", trustcache.LC_CODE_SIGNATURE, 16, sig_off, len(sb))
    hdr = struct.pack("<IIIIIIII", trustcache.MH_MAGIC_64, 0x0100000C, 0, 0x2, 1, len(lc), 0, 0)
    macho = hdr + lc + sb
    assert trustcache.cdhash(macho) == hashlib.sha256(cd).digest()[:20]


def test_dtmerge():
    from halcyon.modules import dtmerge

    def dtn(name, **props):
        n = devicetree.DTNode()
        n.props["name"] = name.encode() + b"\0"
        n.props.update(props)
        return n

    base = dtn("device-tree", compatible=b"J171AP\0iPad7,11\0AppleARM\0")
    armio = dtn("arm-io")
    armio.children.append(dtn("charger", compatible=b"charger,k48\0"))
    base.children.append(armio)
    base.children.append(dtn("baseband"))

    donor = dtn("device-tree")
    darmio = dtn("arm-io")
    darmio.children.append(dtn("aop-audio", compatible=b"aop,audio\0"))
    donor.children.append(darmio)

    ops = [
        {"action": "set-compatible", "path": "", "value": ["D111AP", "iPhone9,4", "AppleARM"]},
        {"action": "set-prop", "path": "arm-io/charger", "name": "compatible", "value_str": "charger,n88"},
        {"action": "delete-node", "path": "baseband"},
        {"action": "copy-node", "donor_path": "arm-io/aop-audio", "to_parent": "arm-io"},
    ]
    out, log = dtmerge.merge_bytes(devicetree.serialize(base), devicetree.serialize(donor), ops)
    r = devicetree.parse(out)
    assert r.compatible() == ["D111AP", "iPhone9,4", "AppleARM"]
    assert devicetree.find(r, "arm-io/charger").compatible() == ["charger,n88"]
    assert devicetree.find(r, "baseband") is None
    assert devicetree.find(r, "arm-io/aop-audio") is not None
    assert len(log) == 4


def test_panic_ips(tmp_path):
    header = '{"bug_type":"210","os_version":"iPhone OS 16.7.10 (20H392)"}'
    body = ('{"build":"20H392","product":"iPhone9,2","kernel":"Darwin Kernel Version 22.6.0",'
            '"panicString":"panic(cpu 0 caller 0x1): Still waiting for root device\\nAppleSEPManager timeout"}')
    f = tmp_path / "panic-full.ips"
    f.write_text(header + "\n" + body)
    pan = panic.parse(f)
    assert pan.product == "iPhone9,2" and pan.build == "20H392"
    assert "rootdev" in pan.categories and "likely" in pan.verdict


def test_panic_text(tmp_path):
    f = tmp_path / "panic.txt"
    f.write_text("Darwin Kernel Version 22.6.0\npanic(cpu 1 caller 0x2): Kernel data abort\n")
    pan = panic.parse(f)
    assert pan.kernel_version.startswith("Darwin") and "panic" in pan.verdict


def test_build_profile(ipsws, tmp_path):
    t, d = ipsws
    prof = tmp_path / "p.toml"
    recipe = tmp_path / "rec.json"
    recipe.write_text('[{"action":"set-compatible","path":"","value":["D111AP","iPhone9,4","AppleARM"]}]')
    prof.write_text(f'''name="t"\ntarget="iPhone9,2"\n
[inputs.base]\npath="{t}"\nversion="15.8.3"\n[inputs.donor]\npath="{d}"\n
[[steps]]\nrun="verify-inputs"\n
[[steps]]\nrun="extract"\ninput="base"\nboard="d11ap"\ncomponents=["DeviceTree"]\n
[[steps]]\nrun="extract"\ninput="donor"\nboard="j171ap"\ncomponents=["DeviceTree"]\n
[[steps]]\nrun="dt-diff"\na="base:DeviceTree"\nb="donor:DeviceTree"\n
[[steps]]\nrun="dt-merge"\na="base:DeviceTree"\nrecipe="{recipe}"\n
[[steps]]\nrun="kernel-patch"\n''')
    assert cli.main(["--home", str(tmp_path / "h"), "build", str(prof), "--workdir", str(tmp_path / "w")]) == 0
    rc = cli.main(["--home", str(tmp_path / "h"), "build", str(prof), "--workdir", str(tmp_path / "w2"), "--no-dry-run"])
    assert rc == 4  # stops at the unimplemented kernel-patch step
    assert (tmp_path / "w2/reports/dt-diff.json").exists()
    assert (tmp_path / "w2/out/DeviceTree.d111ap.dt").exists()  # dt-merge ran before the stub


def test_cli_smoke(ipsws, tmp_path, capsys):
    h = ["--home", str(tmp_path / "h")]
    assert cli.main(h + ["targets"]) == 0
    assert cli.main(h + ["ipsw", str(ipsws[0]), "-c", "--verify"]) == 0
    assert cli.main(h + ["compat", str(ipsws[0]), str(ipsws[1]), "--donor-board", "j171ap"]) == 0
    assert cli.main(h + ["sep", str(ipsws[0])]) == 0
    assert cli.main(h + ["hw", "probe-script"]) == 0
    assert "AppleCLCD" in capsys.readouterr().out
