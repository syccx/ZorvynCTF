# Reverse 技法要点

## 侦察
- 优先跑 `ctf-recon /home/kali/attachments` 定位类型（ELF/PE/APK/PyInstaller/脚本字节码），再用 `ctf-decompile <bin>`（基于 `radare2`/`objdump`）列函数与提取伪 C/反汇编。
- 先跑一遍拿行为样本：输入→输出关系、报错信息往往直接暴露校验逻辑。

## 定位关键逻辑
- 字符串找 "flag"/"correct"/"wrong" 交叉引用，是 90% 题目的入口。
- 反编译看控制流：大量不透明谓词/反调试时，直接用 `gdb` 批处理断点（`gdb -batch`）观测真实执行路径比硬啃更快。
- APK 直接用已预装的 `jadx -d out app.apk` 反编译出完整 Java/Kotlin 源码，并用 `ctf-decompile` 看 native `.so` 导出函数。
- PyInstaller 打包的 `.exe`/ELF 直接用 `/usr/local/bin/pyinstxtractor.py <file>` 解包提取 `.pyc`；异构架构二进制可用 `qemu-x86_64` / `qemu-aarch64` / `qemu-arm` 动态运行。

## 常见坑
- 静态反编译结果有歧义时以动态为准：用 `gdb` / `ltrace` / `strace` 看真实执行路径，不要对着反编译代码脑补。
- 自定义虚拟机题（opcode 解释器）：先 dump 字节码，再逆向解释器结构，最后写脚本逐条翻译，不要手算。
- 加壳先脱壳（upx -d / 查 PE 节区异常）；在壳上花时间不如确认是否加壳。
- 断言式校验（逐字符比较）可以爆破：侧信道（时间/报错分支）或直接约束求解（z3）。
- 多路线、异常处理或回调驱动的校验器：先确认真实 route、异常注册/回调顺序、轮数及原始变换函数。伪入口或局部比较的解不代表原始程序接受；对恢复的候选分别测试格式检查、路径检查和最终比较，保留真实执行轨迹。
- 用脚本重实现变换时，先取原程序的中间态做差分核对，再逆运算；不要为了让候选通过而修改轮数、分支或比较条件。曾被原始 checker 拒绝的候选必须有新的可复现证据才能改判。
