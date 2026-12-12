# RedmiWatch5-ReserchNote
RW5研究笔记  
本人设备为esim版，但此研究笔记大部分内容蓝牙版通用  
## 表盘（Vela小程序）安装提示无存储空间解决办法  | 将O65m（RedmiWatch5 esim）应用安装限制从20个修改为256个
> [!WARNING]
> 本方法仅适用于**Redmi Watch5(esim o65m)**，其他设备未经过验证  
> **刷机有风险**，任何造成设备损坏或数据丢失的后果，**本人概不负责**

本人测试设备以及系统版本：
```text
3.110.078 RedmiWatch5 Esim(o65m)
```
修改方法：使用本仓库中的``patch_rmw5.py``
输入  
```bash
python patch_rmw5.py 3.110.078.zip -o 3.110.078_patched.zip
```
解除20个的安装限制  
或者输入
```bash
python patch_rmw5.py 3.110.078.zip --also-space
```
同时解除350MB的内存限制  
固件请自己去互联网上寻找
### 分析过程  
#### 先看一下系统固件里面的内容

```text
vela_ap.bin          21,979,136   ← 主 AP 固件（Vela/NuttX，含 UI、快应用框架）
vela_ap_f.bin        14,540,800   ← 另一套 AP 镜像（不含 proxyquickapp 代码）
vela_app.bin         97,461,248   ← 应用资源（romfs）
vela_system.bin      72,324,096   ← 系统资源（romfs）
vela_quickapp.bin     9,304,064   ← 预装快应用（romfs：RPK + framework-patches + rpk_info.json）
vela_font.bin        32,867,328   ← 字体（romfs）
vela_watchface.bin   81,273,856   ← 表盘（romfs）

and more...
```

`ota.sh` 只是对每个分区 `dd`：

```sh
echo "install vela_ap.bin"
dd if=/ota/vela_ap.bin of=/dev/ap bs=32768
```

所以改哪个分区的镜像，就改哪个 `.bin`。

先全分区扫字符串，找"快应用安装"相关的代码在哪个镜像：

```bash
for f in fw/*.bin; do
  if grep -aq "miwear_pb_msg_prepare_install" "$f"; then echo "$f"; fi
done
# fw/vela_ap.bin
```
只有 **`vela_ap.bin`** 命中。`vela_quickapp.bin` 只是只读资源，`rpk_info.json` 只是清单，
真正管安装的是 ``vela_ap.bin`` 固件里的 `proxyquickapp` 模块。
#### 符号表是滚木，那我咋去定位

`vela_ap.bin` 没有 ELF 符号表，但保留了日志里的函数名和文件路径（`proxyquickapp/install.c`、
`quickapp_install_prepare` 这类字符串），这就够用了。


#### 反汇编
用 capstone（Thumb-2）直接反汇编，顺便把 `ldr [pc, ...]` 的字面量还原成字符串，
不然一堆 `ldr r1, [pc, #0x38]` 没法读。
```python
import struct
import capstone

BASE = 0x605c0000
d = open("vela_ap.bin", "rb").read()
md = capstone.Cs(capstone.CS_ARCH_ARM,
                 capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
md.detail = True
md.skipdata = True

def cstr(addr):
    off = addr - BASE
    end = d.find(b"\0", off)
    raw = d[off:off + min(end - off, 80)]
    return raw.decode() if len(raw) >= 3 and all(32 <= c < 127 for c in raw) else None

def dis(start, end):
    for ins in md.disasm(d[start:end], BASE + start):
        extra = ""
        if ins.mnemonic.startswith("ldr") and "[pc" in ins.op_str:
            for op in ins.operands:
                if op.type == capstone.arm.ARM_OP_MEM and op.mem.base == capstone.arm.ARM_REG_PC:
                    lit = ((ins.address + 4) & ~3) + op.mem.disp
                    val = struct.unpack("<I", d[lit - BASE:lit - BASE + 4])[0]
                    s = cstr(val)
                    extra = f"   ; ={val:#010x}" + (f'  "{s}"' if s else "")
        print(f"{ins.address:08x}: {ins.bytes.hex():12s} {ins.mnemonic:8s} {ins.op_str}{extra}")

dis(0x4882b0, 0x488340)
```
---

反汇编结果（已加注释）：  

```asm
60a482b0  push  {r4, r5, r6, r7, lr}
60a482b2  sub   sp, #0x54
60a482b4  ldr   r6, [pc, #0x90]        ; =0x61b8cbc0  安装状态全局
60a482b8  ldrb.w r4, [r6, #0x40]       ; state
60a482bc  cmp   r4, #1
60a482be  bhi   0x60a48330            ; state > 1 -> 忙/错误
60a482c0  mov   r5, r0
60a482c2  movs  r1, #0xd
60a482c4  mov   r0, r7
60a482c6  bl    0x60b52d4c            ; 取系统属性/状态
60a482ca  ldrb  r4, [r7]
60a482cc  cmp   r4, #1
60a482ce  beq   0x60a4831e
60a482d0  bl    0x60a487d4            ; r0 = 已安装快应用数量
60a482d4  cmp   r0, #0x13             ; AAAA安装数量批发：数量 > 19 即拒绝
60a482d6  bgt   0x60a48326            ; -> movs r4,#3; 返回 3
60a482d8  ldr   r0, [pc, #0x70]        ; ="/data"
60a482da  add.w r1, r7, #8
60a482de  bl    0x60b77708            ; statfs("/data", buf)
60a482e2  mov   r4, r0
60a482e4  cbnz  r0, 0x60a48326
60a482e6  ldrd  r3, r1, [r7, #0x20]    ; buf+0x18 = f_bfree (64bit)
60a482ea  ldr   r0, [r7, #0x10]        ; buf+0x08 = f_bsize
60a482ec  umull r2, r3, r3, r0
60a482f0  mla   r3, r0, r1, r3
60a482f4  cmp.w r2, #0x15e00000        ; 空闲 < 约 350MB 也拒绝
60a482f8  sbcs  r3, r3, #0
60a482fc  blo   0x60a48326
60a482fe  movs  r3, #1
60a48300  strd  r4, r4, [r6, #0x44]
60a48304  strb.w r3, [r6, #0x40]       ; state = 1 (prepared)
60a48308  movs  r2, #0x40
60a4830a  ldr   r1, [r5]
60a4830c  mov   r0, r6
60a4830e  bl    0x606062f8            ; 保存文件名
60a48312  movs  r0, #6
60a48314  ldr   r3, [pc]               ; "quickapp_install_prepare"
60a48316  ldr   r2, [pc]               ; "qapp"
60a48318  ldr   r1, [pc]               ; "[%s] %s: prepared to receive rpk file."
60a4831a  bl    0x60606568            ; log
60a4831e  mov   r0, r4                ; 返回
...
60a48326  movs  r4, #3                 ; 失败码 3
60a48328  mov   r0, r4
60a4832a  add   sp, #0x4c
60a4832c  pop   {r4, r5, r6, r7, pc}
```
这里可以看见：
1. **`cmp r0, #0x13` 就是 20 个上限**：19 通过，20 拒绝，所以第 21 个开始失败（`>19`）。
2. **计数超限和磁盘空间不足跳到同一个失败标签** `0x60a48326`，都返回 3。
   这解释了为什么数量限制会提示"存储空间不足"——它复用了存储错误的返回码。
3. 空间检查的阈值是 `0x15e00000`（约 350MB 空闲），正常机器不会触发（难道有人在手表里装原神？！）。

原指令：

```text
60a482d4  1328  cmp r0, #0x13
```

Thumb 的 `cmp r0, #imm8` 编码是 `0x2800 | imm8`，换成立即数 `0xFF`：

```text
60a482d4  ff28  cmp r0, #0xff
```

- 上限从 20 变成 256；
- 后面的 statfs 空间检查保持原样。

对应文件偏移：

```text
文件偏移 = 0x60a482d4 - 0x605c0000 = 0x4882d4
```

用十六进制编辑器打开 `vela_ap.bin`，跳到 `0x4882D4`：

```text
改前: 13 28 26 DC
改后: FF 28 26 DC
```

**只改 1 个字节 就可以解决这个问题**

小米你坏事做尽啊.png

##  Lua表盘制作
🐶🐔🌿的🐒工程师，把Lua表盘砍了，无解了...  
除非ota回来  

## 关于Esim版的芯片  
该表里有3个Xring芯片，并且有一个芯片支持WIFI6（疑似支持ffmpeg）  
也不知道米工程师怎么想的，不开放WIFI功能  
如果想启用Xring，需要前往设置——网络与连接——移动网络——通讯（启动手表通讯能力）中启用  
开启之后会有些许的功耗增加  
如果你有感觉手表卡顿，可以试试启用这个来解决  

## 关于小程序兼容问题&是否可安装其他设备的vela小程序
理论来说是可以的，但可能会有UI bug  
在米的https://iot.mi.com/vela/quickapp 中，虽然没写有自动多屏适配功能  
但我用Aiot IDE测试，大部分是可以用的  
所以，如果你觉得5的程序少，可以试着把4的装进去（但可能有bug，若出问题本人不负任何责任）  
比如我就把4的五子棋（BYGiveMeFive）装到了5上，但是无BUG，完美运行  
## 1.2.174系统内部信息
```
persist.bt_framework=20230931
persist.mac_bt=7C:03:5E:00:00:00
persist.at_proxy.sim_id=0
persist.system_novice_guidance=0
persist.autorun.modemservice=1
persist.autorun.xrtfservice=1
persist.bt_lowpower_flag=0
persist.watchface.video_flag=0
persist.bluetooth.a2dp.offloading=1
persist.bluetooth.hfp.offloading=1
persist.bluetooth.lea.offloading=1
ro.product.device.devicetype=watch
ro.product.device.screenshape=rect
ro.product.device.screendensity=2
ro.build.fac.version=CONBINE_LTALM055_T674
```

## 3.110.078 扩展固件补丁（仅修改 `vela_ap.bin`，实机验证）

在原有 20 个快应用限制基础上，`patch_rmw5.py` 保持默认参数 100% 兼容，并新增以下可选补丁（基址 `0x605C0000`）：

```bash
# 一键启用全部扩展补丁（支持 --dry-run 仅校验字节不写入）
python3 patch_rmw5.py 3.110.078.zip --all-extra -o 3.110.078_mod.zip
```

| 功能 | CLI 参数 | 文件偏移 / VA | 改前 -> 改后 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| 表盘市场安装上限 `20 -> 256` | `--watchface-limit` | `0x55EC10` (`0x60B1EC10`) | `13 2c` -> `ff 2c` | `cmp r4, #0x13` 改为 `#0xff` |
| 预留空间下限 `350MB -> 32MB` | `--space-32m` | `0x4882F4` / `0x55EC2E` | `b2 f1 af 5f` -> `b2 f1 00 7f` | 快应用与表盘均改为 `cmp.w r2, #0x02000000`，保留 32MB 安全余量 |
| 连接 iOS 保留第三方快应用 | `--ios-quickapp-keep` | `0x48ABB0` / `0x48AC9C` / `0x48AFE0` | `2e d1`/`1f d1`/`18 d1` -> `e0` | 绕过 `phone_type == 2`（iOS 小米运动健康）隐藏/注销第三方快应用逻辑 |
| 解除后台 60s 强杀快应用 | `--qapp-bg-keepalive` | `0x489018` (`0x60A49018`) | `90 b5` -> `70 47` | `proxyquickapp` `music_timeout_cb` 直接 `bx lr` |
| 息屏/后台保留快应用 JS 定时器 | `--qapp-bg-timers` | `0x7AAD18` (`0x60D6AD18`) | `2d e9 f0 43 85 b0` -> `01 20 01 21 70 47` | `AIOTJS::__timer_run`（仅绑定 `stopTimer`/`resumeTimer`）直接返回 `JS_TRUE` |
| 设置项「心率广播」置顶 | `--hr-broadcast-top` | `0x14AD49C..0x14AD560` | 196B 旋转 `[6]->[0]` | 将设置列表 `[6]` 的心率广播移到第 `[0]` 项 |
| 「心率广播」跳过二次确认弹窗 | `--hr-broadcast-direct` | 对应条目 `+0x0C` | `37 00 00 00` -> `38 00 00 00` | 子页面 ID 从 `0x00160037` 改为 `0x00160038` 直达开关 |
| 表盘「指南针」组件一键开广播 | `--wf-compass-hr-broadcast` | `0x96F878` / `0x96F8EA` / `0x96F97C` | 见源码 | 将 `image_click_cb` 中 `app_id=0x18` 重定向至 `0x00160038` |
| LVGL 触控跟手度微调 | `--ui-snappy` | `0x44A49C` (`0x60A0A49C`) | `0a 0a 03 32 90 01 64 00` -> `06 07 03 28 2c 01 50 00` | `scroll_limit 10->6`, `scroll_throw 10->7`, `gesture 50->40`, `longpress 400->300ms` |

