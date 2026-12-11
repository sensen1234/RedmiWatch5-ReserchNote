#!/usr/bin/env python3
"""
Redmi Watch 5 eSIM (Vela) - unlock the 20 quick-app install limit.

The limit lives in vela_ap.bin, function quickapp_install_prepare
(VA 0x60a482b0, image base 0x605c0000):

    60a482d0  bl   app_count()
    60a482d4  cmp  r0, #0x13        ; count > 19  -> refuse
    60a482d6  bgt  fail             ; fail returns 3 = "no space" to the phone

Patch: cmp r0, #0x13  ->  cmp r0, #0xff   (2 bytes, same instruction length)

Usage:
    python patch_rmw5.py 3.110.078.zip -o 3.110.078_patched.zip
    python patch_rmw5.py 3.110.078.zip --also-space   # additionally drop the
                                                      # 0x15e00000 free-space gate
"""
import argparse
import hashlib
import os
import sys
import zipfile

GATE_OFF = 0x4882D4          # file offset inside vela_ap.bin
GATE_OLD = bytes.fromhex('1328')   # cmp r0, #0x13
GATE_NEW = bytes.fromhex('ff28')   # cmp r0, #0xff
SPACE_BLO_OFF = 0x4882FC     # blo after cmp.w r2, #0x15e00000
SPACE_BLO_OLD = bytes.fromhex('13d3')  # blo 0x60a48326
SPACE_BLO_NEW = bytes.fromhex('00bf')  # nop

AP_NAME = 'vela_ap.bin'


def patch_ap(ap, also_space):
    if ap[GATE_OFF:GATE_OFF + 2] != GATE_OLD:
        raise SystemExit(
            'gate bytes not found at %#x (got %s) - wrong firmware or already patched'
            % (GATE_OFF, ap[GATE_OFF:GATE_OFF + 4].hex()))
    ap[GATE_OFF:GATE_OFF + 2] = GATE_NEW

    if also_space:
        if ap[SPACE_BLO_OFF:SPACE_BLO_OFF + 2] != SPACE_BLO_OLD:
            raise SystemExit('space-gate bytes not found at %#x' % SPACE_BLO_OFF)
        ap[SPACE_BLO_OFF:SPACE_BLO_OFF + 2] = SPACE_BLO_NEW


def main():
    ap_ = argparse.ArgumentParser()
    ap_.add_argument('zip_in')
    ap_.add_argument('-o', '--out')
    ap_.add_argument('--also-space', action='store_true')
    args = ap_.parse_args()

    src = args.zip_in
    out = args.out or os.path.splitext(src)[0] + '_patched.zip'
    if os.path.abspath(out) == os.path.abspath(src):
        raise SystemExit('refusing to overwrite the input zip')

    with zipfile.ZipFile(src) as zin:
        names = zin.namelist()
        if AP_NAME not in names:
            raise SystemExit('%s not found in %s' % (AP_NAME, src))
        ap = bytearray(zin.read(AP_NAME))
        before = hashlib.sha256(ap).hexdigest()
        patch_ap(ap, args.also_space)
        after = hashlib.sha256(ap).hexdigest()

        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = bytes(ap) if info.filename == AP_NAME else zin.read(info.filename)
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = info.external_attr
                zout.writestr(zi, data)

    print('gate  %#x  %s -> %s' % (GATE_OFF, GATE_OLD.hex(), GATE_NEW.hex()))
    if args.also_space:
        print('space %#x  %s -> %s' % (SPACE_BLO_OFF, SPACE_BLO_OLD.hex(), SPACE_BLO_NEW.hex()))
    print('vela_ap.bin sha256 %s -> %s' % (before, after))
    print('written', out, os.path.getsize(out))


if __name__ == '__main__':
    main()
