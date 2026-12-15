# Pwn 技法要点

## 侦察
- 优先跑 `ctf-recon /home/kali/attachments`（含 `file` + `checksec` + 函数表）：看架构、RELRO、NX、PIE、canary，直接决定可用手法集合。
- 有源码先读源码；无源码用 `ctf-decompile <bin> main` 定位 main→菜单函数，找 read/strcpy/printf 的边界；动态调偏移直接用 `gdb`（已配 GEF 时可用 `pattern` / `vmmap` / `heap`）。

## 手法选择
- 栈题：先算偏移（cyclic 模式），再按保护选 ret2libc / ret2csu / ROP；泄露 libc 后用已预装的 `one_gadget` 查一键 gadget、用 `patchelf` 替换本地 libc/ld 调试，别猜。
- 堆题：glibc 2.27/2.31/2.35 的 tcache 行为差异巨大，先确认版本再选 tcache poisoning / fastbin attack / house-of-*。
- 格式化字符串：先确定可写点与偏移（%N$p 枚举），%n 写入优先打返回地址/GOT。
- shellcode：NX 开着就别想 shellcode，想 ROP；沙箱题先用 `seccomp-tools dump ./bin` 读 seccomp 规则再选 orw。

## 常见坑
- 本地能打通远程打不通：先检查 libc 版本差异、环境变量对栈布局的影响；远程偏移用本地核心文件验证过的才是真的。
- pwntools 的 process() 与远程交互缓冲不同，脚本里 recv 逻辑要按提示符逐段同步，避免 cat flag 输出被吞。
- 先以最小样本确认输入协议、解析格式、每条菜单命令的真实写入目标，以及进程实际加载的 libc。源码函数名或脚本变量名不能代替内存观测；泄露的地址、符号偏移和模块基址要分清，并检查推导出的基址对齐与多个符号的一致性。
- glibc 2.34+ 不能仅因符号表存在 __free_hook/__malloc_hook 就假定运行路径仍调用它们；以实际调用点和运行验证选择攻击面。
- ret2dlresolve 等路线需核对重定位目标与页对齐后的 RELRO 保护范围、动态解析器的栈空间和工作目录。先证明写入原语/解析路径可达，再叠加后续链，失败时记录具体阻断点。
- 拿到 shell 后第一件事 `ls /` 与 `cat /flag*`——flag 位置千奇百怪，home 目录、根目录、环境变量都可能是。
