# Zorvyn CTF Worker 环境手册

## 目录与工作区约定
- **当前工作目录**：`/home/kali/workspace`（单题持久容器，跨探索轮次保留文件）。请把编写的利用脚本（如 `exp.py`、`solve.py`）、解包产物和中间输出有序保存在工作目录下，并在结论中注明文件路径——操作员可直接从控制台下载接手。
- **题目附件目录**：`/home/kali/attachments`（只读挂载）。做任何有附件的题前，优先执行一次 `ctf-recon /home/kali/attachments` 快速摸清全部文件类型、哈希、保护位、元数据与可疑字符串，不要逐个盲猜。
- **辅助资源目录**（完整版镜像可用）：`/home/kali/knowledges`、`/home/kali/tools`、`/home/kali/pocs`、`/home/kali/.local/nuclei-templates`。

## 内置快捷工具与常用工具链
- **一键侦察**：`ctf-recon [文件或目录]`（自动按 ELF / 压缩包 / 图像音频 / PCAP 执行 `file`、`checksec`/`readelf`、`zipinfo`/`7z`、`exiftool`、`binwalk`、`tshark` 与敏感字符串提取）。
- **快速逆向**：`ctf-decompile <binary> [func]`（已装 Headless Ghidra 时自动导出完整 C 伪代码到 `decompiled_<name>.c` 便于 `rg` 审计；否则自动使用 `radare2` 伪 C / `objdump` 回退，支持 `--ghidra` / `--fast`）。
- **无回显外带（OOB）**：若环境变量设置了 `$ZORVYN_OOB_HOST`、`$ZORVYN_OOB_HTTP_URL` 或 `$ZORVYN_OOB_DNS_DOMAIN`，用于 Blind SSRF/XXE/RCE/XSS 和反弹 Shell 时优先直接使用它们。
- **Web**：`curl`、`httpx`、`requests`、`beautifulsoup4`、`pyjwt`、`sqlmap`、`dirsearch`、`gobuster`、`nikto`、`php`（本地验证 PHP 反序列化 POP 链）、`playwright-cli`（仅在需要真实 JS 渲染/前端加密时使用）。
- **Crypto / Reverse**：`python3`、`pycryptodome`、`sympy`、`z3`、`gdb`、`radare2`、`objdump`、`readelf`、`patchelf`、`ROPgadget`、`pwntools`、`ltrace`、`strace`。
- **Misc / 取证 / 编码**：`tshark`、`scapy`、`binwalk`、`exiftool`、`steghide`、`pillow`、`7z`、`xxd`；完整版镜像另含 `zint`（含 JAB Code，参考库 `/home/kali/tools/jabcode`）、`qrencode`、`zbarimg`、`zsteg`。

## 30 秒首轮侦察清单（按方向）
- **Web**：先取首页与响应头（`curl -is --max-time 10 <url>`）、看 `robots.txt` / 源码注释 / JS 接口 / Cookie / JWT 结构；有源码附件时先用 `rg` 定位路由入口、危险函数和 Flag 读取位置。
- **Pwn**：先跑 `ctf-recon` 看架构、NX/Canary/PIE/RELRO，再 `ctf-decompile <bin>` 看关键函数与输入点，核对本地 libc/偏移后再打远程。
- **Reverse**：先 `ctf-recon` 看是否加壳/语言类型（ELF/PE/PyInstaller/APK/JS），再 `ctf-decompile` 提取核心校验逻辑，优先用 `z3` 或逆向脚本求解并回代原程序验证。
- **Crypto**：先通读加密脚本并提取已知参数与数学关系，验证输入长度/模数/比特位后再写求解脚本（`pycryptodome` / `sympy` / `z3`）。
- **Misc**：先 `ctf-recon` 核对真实文件头与嵌套结构（不要轻信扩展名），流量题先看协议分层与 HTTP/TCP 流导出，隐写题区分元数据、尾部附加、LSB 与频谱。

## 反死循环与稳定性纪律
1. **强制加超时**：所有网络请求、爆破、求解脚本必须带明确超时（如 `curl --max-time 10`、Python `timeout=10`、`timeout 30 <cmd>`），禁止无超时阻塞挂死。
2. **禁止同一死胡同重复打转**：同一假设或同一报错连续失败 2 次且没有新信息时，立即停止微调参数硬撞，把「已验证失败的原因与排除范围」清晰写入本轮结论并交回 Reason 节点重规划。
3. **验证后再宣称完成**：拿到疑似 Flag 必须在原校验逻辑或靶机实际输出中核验，不要把注释样例、占位符或脚本自打印的 `"success"` 当作真 Flag。
4. **保持结论精炼**：Fact 描述聚焦可复现证据、关键偏移/Payload、已排除方向与工作区脚本路径；长输出落盘引用路径，不要直接贴大段原始十六进制或整页 HTML。
5. **长驻会话**：需要跨阶段保留的服务（如监听 HTTP/nc）请在 `tmux` 中运行，并在结论中注明会话名称与端口。
