#!/usr/bin/env python3
"""
Redmi Watch 5 eSIM (o65m, FW 3.110.078) - Safe constant/table patcher for vela_ap.bin.

Base limit patch lives in quickapp_install_prepare (VA 0x60a482b0, base 0x605c0000):

    60a482d0  bl   app_count()
    60a482d4  cmp  r0, #0x13        ; count > 19  -> refuse
    60a482d6  bgt  fail             ; fail returns 3 = "no space" to the phone

Default behavior is 100% compatible with original patch_rmw5.py (unlocks 20 -> 256 QuickApps).
Optional flags add watchface limit unlock, 32 MB free-space reserve, iOS QuickApp retention,
background keep-alive & timer persistence, Heart Rate Broadcast quick shortcuts, and LVGL touch tuning.

Usage:
    python patch_rmw5.py 3.110.078.zip -o 3.110.078_patched.zip
    python patch_rmw5.py 3.110.078.zip --also-space
    python patch_rmw5.py 3.110.078.zip --all-extra -o 3.110.078_mod.zip
    python patch_rmw5.py 3.110.078.zip --all-extra --dry-run
"""
import argparse
import hashlib
import os
import zipfile

BASE_ADDR = 0x605C0000
AP_NAME = 'vela_ap.bin'

# 1. QuickApp install limit (20 -> 256) & optional full space-gate bypass
GATE_OFF = 0x4882D4                    # VA 0x60a482d4
GATE_OLD = bytes.fromhex('1328')       # cmp r0, #0x13
GATE_NEW = bytes.fromhex('ff28')       # cmp r0, #0xff
SPACE_BLO_OFF = 0x4882FC               # VA 0x60a482fc
SPACE_BLO_OLD = bytes.fromhex('13d3')  # blo 0x60a48326
SPACE_BLO_NEW = bytes.fromhex('00bf')  # nop

# 2. Market watchface install limit (20 -> 256) & 32 MB free-space reserve (350 MB -> 32 MB)
WF_LIMIT_OFF = 0x55EC10                # VA 0x60b1ec10
WF_LIMIT_EXPECT = bytes.fromhex('132c01d9')
WF_LIMIT_NEW = bytes.fromhex('ff2c')   # cmp r4, #0xff

QA_SPACE_OFF = 0x4882F4                # VA 0x60a482f4
WF_SPACE_OFF = 0x55EC2E                # VA 0x60b1ec2e
SPACE_32M_EXPECT = bytes.fromhex('b2f1af5f73f10003')
SPACE_32M_NEW = bytes.fromhex('b2f1007f')  # cmp.w r2, #0x02000000 (32 MB)

# 3. Keep QuickApps when connected to official iOS Mi Fitness (phone_type == 2)
IOS_QA_STATE_OFF = 0x48ABB0            # VA 0x60a4abb0 (system_state_change_cb)
IOS_QA_STATE_OLD = bytes.fromhex('2ed1')
IOS_QA_STATE_NEW = bytes.fromhex('2ee0')  # b 0x60a4ac10

IOS_QA_REG_OFF = 0x48AC9C              # VA 0x60a4ac9c (quickapp_register_app)
IOS_QA_REG_OLD = bytes.fromhex('1fd1')
IOS_QA_REG_NEW = bytes.fromhex('1fe0')    # b 0x60a4acde

IOS_QA_BOOT_OFF = 0x48AFE0             # VA 0x60a4afe0 (register_based_on_phone)
IOS_QA_BOOT_OLD = bytes.fromhex('18d1')
IOS_QA_BOOT_NEW = bytes.fromhex('18e0')   # b 0x60a4b014

# 4. Background QuickApp keep-alive & screen-off JS timers
QAPP_BG_TIMEOUT_OFF = 0x489018         # VA 0x60a49018 (music_timeout_cb)
QAPP_BG_TIMEOUT_EXPECT = bytes.fromhex('90b58fb0144c02af')
QAPP_BG_TIMEOUT_NEW = bytes.fromhex('7047')  # bx lr

QAPP_STOP_TIMER_OFF = 0x7AAD18         # VA 0x60d6ad18 (AIOTJS::__timer_run)
QAPP_STOP_TIMER_EXPECT = bytes.fromhex('2de9f04385b0')
QAPP_STOP_TIMER_NEW = bytes.fromhex('012001217047')  # movs r0, #1; movs r1, #1; bx lr (JS_TRUE)

# 5. Settings Heart Rate Broadcast quick access & Watchface Compass widget redirect
MENU_TABLE_OFF = 0x14AD49C
MENU_ENTRY_SIZE = 28
MENU_ENTRY_0_EXPECT = bytes.fromhex('b0622961502b296100000000350000000a0000002d69a76000000000')
MENU_ENTRY_6_EXPECT = bytes.fromhex('f46329612464296100000000370000000a0000002d69a76000000000')

WF_CLICK_CMP_OFF = 0x96F878            # VA 0x60f2f878 (image_click_cb)
WF_CLICK_CMP_EXPECT = bytes.fromhex('422dc7e91386')
WF_CLICK_CMP_NEW = bytes.fromhex('182d')  # cmp r5, #0x18 (Compass widget app_id)

WF_CLICK_BODY_OFF = 0x96F8EA           # VA 0x60f2f8ea (image_click_cb)
WF_CLICK_BODY_EXPECT = bytes.fromhex('c7e905132549254b79629b683a739847')
WF_CLICK_BODY_NEW = bytes.fromhex('b96000bf00bf254b00bf5b6800bf')

WF_CLICK_LIT_OFF = 0x96F97C            # VA 0x60f2f97c ("com.synapsor.watch.xiaomi" -> 0x00160038)
WF_CLICK_LIT_EXPECT = bytes.fromhex('207d9061')
WF_CLICK_LIT_NEW = bytes.fromhex('38001600')

# 6. LVGL indev touch & scroll responsiveness defaults
UI_INDEV_PARAMS_OFF = 0x44A49C         # VA 0x60a0a49c
UI_INDEV_PARAMS_EXPECT = bytes.fromhex('0a0a033290016400')
UI_INDEV_PARAMS_NEW = bytes.fromhex('060703282c015000')


def patch_bytes(ap, off, expected, repl, label):
    actual = bytes(ap[off:off + len(expected)])
    if actual != expected:
        raise SystemExit(
            '[%s] expected bytes not found at %#x (VA %#010x): expected %s, got %s'
            % (label, off, BASE_ADDR + off, expected.hex(), actual.hex()))
    ap[off:off + len(repl)] = repl
    return '  %-38s %#08x (VA %#010x)  %s -> %s' % (
        label, off, BASE_ADDR + off, expected[:len(repl)].hex(), repl.hex())


def patch_ap(ap, args):
    notes = []
    notes.append(patch_bytes(ap, GATE_OFF, GATE_OLD, GATE_NEW, 'quickapp_limit (20 -> 256)'))

    if args.also_space:
        notes.append(patch_bytes(ap, SPACE_BLO_OFF, SPACE_BLO_OLD, SPACE_BLO_NEW, 'quickapp_space_nop'))

    if args.watchface_limit:
        notes.append(patch_bytes(ap, WF_LIMIT_OFF, WF_LIMIT_EXPECT, WF_LIMIT_NEW, 'watchface_limit (20 -> 256)'))

    if args.space_32m:
        notes.append(patch_bytes(ap, QA_SPACE_OFF, SPACE_32M_EXPECT, SPACE_32M_NEW, 'quickapp_space_reserve (32MB)'))
        notes.append(patch_bytes(ap, WF_SPACE_OFF, SPACE_32M_EXPECT, SPACE_32M_NEW, 'watchface_space_reserve (32MB)'))

    if args.ios_quickapp_keep:
        notes.append(patch_bytes(ap, IOS_QA_STATE_OFF, IOS_QA_STATE_OLD, IOS_QA_STATE_NEW, 'ios_quickapp_keep (state_cb)'))
        notes.append(patch_bytes(ap, IOS_QA_REG_OFF, IOS_QA_REG_OLD, IOS_QA_REG_NEW, 'ios_quickapp_keep (register)'))
        notes.append(patch_bytes(ap, IOS_QA_BOOT_OFF, IOS_QA_BOOT_OLD, IOS_QA_BOOT_NEW, 'ios_quickapp_keep (boot)'))

    if args.qapp_bg_keepalive:
        notes.append(patch_bytes(
            ap, QAPP_BG_TIMEOUT_OFF, QAPP_BG_TIMEOUT_EXPECT, QAPP_BG_TIMEOUT_NEW, 'qapp_bg_keepalive (music_cb)'))

    if args.qapp_bg_timers:
        notes.append(patch_bytes(
            ap, QAPP_STOP_TIMER_OFF, QAPP_STOP_TIMER_EXPECT, QAPP_STOP_TIMER_NEW, 'qapp_bg_timers (__timer_run)'))

    # IMPORTANT: Apply --hr-broadcast-top before --hr-broadcast-direct
    hr_entry_off = MENU_TABLE_OFF + 6 * MENU_ENTRY_SIZE
    if args.hr_broadcast_top:
        e0_off = MENU_TABLE_OFF
        e6_off = MENU_TABLE_OFF + 6 * MENU_ENTRY_SIZE
        e0 = bytes(ap[e0_off:e0_off + MENU_ENTRY_SIZE])
        e6 = bytes(ap[e6_off:e6_off + MENU_ENTRY_SIZE])
        if e0 != MENU_ENTRY_0_EXPECT:
            raise SystemExit('[hr_broadcast_top] entry[0] mismatch at %#x: %s' % (e0_off, e0.hex()))
        if e6 != MENU_ENTRY_6_EXPECT:
            raise SystemExit('[hr_broadcast_top] entry[6] mismatch at %#x: %s' % (e6_off, e6.hex()))
        span_end = e6_off + MENU_ENTRY_SIZE
        shifted = bytes(ap[e0_off:e6_off])
        ap[e0_off:e0_off + MENU_ENTRY_SIZE] = e6
        ap[e0_off + MENU_ENTRY_SIZE:span_end] = shifted
        hr_entry_off = e0_off
        notes.append('  %-38s %#08x..%#08x (196B rotated [6]->[0])' % ('hr_broadcast_top', e0_off, span_end))

    if args.hr_broadcast_direct:
        if bytes(ap[hr_entry_off:hr_entry_off + MENU_ENTRY_SIZE]) != MENU_ENTRY_6_EXPECT:
            raise SystemExit('[hr_broadcast_direct] hr entry mismatch at %#x' % hr_entry_off)
        notes.append(patch_bytes(
            ap, hr_entry_off + 0x0C, bytes.fromhex('37000000'), bytes.fromhex('38000000'), 'hr_broadcast_direct'))

    if args.wf_compass_hr_broadcast:
        notes.append(patch_bytes(
            ap, WF_CLICK_CMP_OFF, WF_CLICK_CMP_EXPECT, WF_CLICK_CMP_NEW, 'wf_compass_hr_broadcast (cmp)'))
        notes.append(patch_bytes(
            ap, WF_CLICK_BODY_OFF, WF_CLICK_BODY_EXPECT, WF_CLICK_BODY_NEW, 'wf_compass_hr_broadcast (body)'))
        notes.append(patch_bytes(
            ap, WF_CLICK_LIT_OFF, WF_CLICK_LIT_EXPECT, WF_CLICK_LIT_NEW, 'wf_compass_hr_broadcast (lit)'))

    if args.ui_snappy:
        notes.append(patch_bytes(
            ap, UI_INDEV_PARAMS_OFF, UI_INDEV_PARAMS_EXPECT, UI_INDEV_PARAMS_NEW, 'ui_snappy (LVGL indev)'))

    return notes


def parse_args():
    ap_ = argparse.ArgumentParser(
        description='Constant/table patcher for Redmi Watch 5 eSIM (o65m, FW 3.110.078)')
    ap_.add_argument('zip_in', help='Path to stock 3.110.078.zip')
    ap_.add_argument('-o', '--out', help='Output patched OTA .zip path')
    ap_.add_argument('--dry-run', action='store_true', help='Verify bytes and print patches without writing output')
    ap_.add_argument('--also-space', action='store_true', help='Disable QuickApp 350 MB free-space gate (nop)')
    ap_.add_argument('--watchface-limit', action='store_true', help='Unlock market watchface limit (20 -> 256)')
    ap_.add_argument('--space-32m', action='store_true', help='Lower QuickApp & Watchface free-space reserve (350 MB -> 32 MB)')
    ap_.add_argument('--ios-quickapp-keep', action='store_true', help='Keep QuickApps when paired with iOS Mi Fitness')
    ap_.add_argument('--qapp-bg-keepalive', action='store_true', help='Disable 60s background QuickApp kill timer')
    ap_.add_argument('--qapp-bg-timers', action='store_true', help='Keep QuickApp JS timers alive in background / screen-off')
    ap_.add_argument('--hr-broadcast-top', action='store_true', help='Move Heart Rate Broadcast to top of Settings menu')
    ap_.add_argument('--hr-broadcast-direct', action='store_true', help='Skip confirm popup when opening Heart Rate Broadcast')
    ap_.add_argument('--wf-compass-hr-broadcast', action='store_true', help='Redirect watchface Compass widget tap (0x18) to HR Broadcast')
    ap_.add_argument('--ui-snappy', action='store_true', help='Tune LVGL touch/scroll/long-press responsiveness')
    ap_.add_argument('--all-extra', action='store_true', help='Enable all extra patches above alongside default 256 QuickApp limit')
    args = ap_.parse_args()

    if args.also_space and args.space_32m:
        ap_.error('--also-space and --space-32m are mutually exclusive')

    if args.all_extra:
        args.watchface_limit = True
        if not args.also_space:
            args.space_32m = True
        args.ios_quickapp_keep = True
        args.qapp_bg_keepalive = True
        args.qapp_bg_timers = True
        args.hr_broadcast_top = True
        args.hr_broadcast_direct = True
        args.wf_compass_hr_broadcast = True
        args.ui_snappy = True

    return args


def main():
    args = parse_args()
    src = args.zip_in
    out = args.out or os.path.splitext(src)[0] + '_patched.zip'
    if not args.dry_run and os.path.abspath(out) == os.path.abspath(src):
        raise SystemExit('refusing to overwrite the input zip')

    with zipfile.ZipFile(src) as zin:
        names = zin.namelist()
        if AP_NAME not in names:
            raise SystemExit('%s not found in %s' % (AP_NAME, src))
        ap = bytearray(zin.read(AP_NAME))
        before = hashlib.sha256(ap).hexdigest()
        notes = patch_ap(ap, args)
        after = hashlib.sha256(ap).hexdigest()

        for line in notes:
            print(line)
        print('vela_ap.bin sha256 %s -> %s' % (before, after))

        if args.dry_run:
            print('dry-run complete; no output written')
            return

        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = bytes(ap) if info.filename == AP_NAME else zin.read(info.filename)
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = info.external_attr
                zout.writestr(zi, data)

    print('written', out, os.path.getsize(out))


if __name__ == '__main__':
    main()
