# Pwn 技法要点

## 侦察
- `file` + `checksec` 先行：看架构、RELRO、NX、PIE、canary，直接决定可用手法集合。
- 有源码先读源码；无源码用反编译器定位 main→菜单函数，找 read/strcpy/printf 的边界。

## 手法选择
- 栈题：先算偏移（cyclic 模式），再按保护选 ret2libc / ret2csu / ROP；泄露 libc 用已给的 libc 版本算偏移，别猜。
- 堆题：glibc 2.27/2.31/2.35 的 tcache 行为差异巨大，先确认版本再选 tcache poisoning / fastbin attack / house-of-*。
- 格式化字符串：先确定可写点与偏移（%N$p 枚举），%n 写入优先打返回地址/GOT。
- shellcode：NX 开着就别想 shellcode，想 ROP；沙箱题先读 seccomp 规则再选 orw。

## 常见坑
- 本地能打通远程打不通：先检查 libc 版本差异、环境变量对栈布局的影响；远程偏移用本地核心文件验证过的才是真的。
- pwntools 的 process() 与远程交互缓冲不同，脚本里 recv 逻辑要按提示符逐段同步，避免 cat flag 输出被吞。
- 拿到 shell 后第一件事 `ls /` 与 `cat /flag*`——flag 位置千奇百怪，home 目录、根目录、环境变量都可能是。
