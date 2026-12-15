# Misc 技法要点

## 附件先行
- 先跑 `ctf-recon /home/kali/attachments` 核对真实文件头、元数据、嵌套结构与协议分层，扩展名经常撒谎。
- 图片：exiftool 元数据 → `pngcheck -v` 查 PNG CRC/宽高篡改 → binwalk / `foremost` 雕刻嵌入文件 → steghide/zsteg（LSB）→ 常规二维码直接 `zbarimg` 识别。
- 压缩包：伪加密（ZIP 的加密标志位、RAR 的头部标志）→ `fcrackzip` 字典/掩码爆破 → 已知明文攻击（crc32 碰撞对短内容）。
- 内存与磁盘取证：`.raw`/`.vmem` 内存镜像直接用 `vol`（volatility3）；`.img`/`.dd` 磁盘镜像用 `fls`/`icat`（sleuthkit）。
- 音频隐写：可用 `sox` / `ffmpeg` 转换、倒放或生成频谱图，配合 Python `wave`/FFT 分析。
- 流量包：用 `tshark -q -z io,phs` 看协议分层，先看 DNS/HTTP 明文，再追 TCP 流（`tshark -q -z follow,tcp,ascii,N`），USB 键盘鼠标流量用 `scapy`/`tshark` 按 HID 8 字节解析。

## 认证流量与加密卷
- NTP/UDP 123 不能只按时间同步或隐写处理：检查 48 字节标准头后的 key ID 与摘要；68 字节响应是 MS-SNTP/Timeroasting 的候选信号，需要结合报文方向、认证字段和 RID 验证，不能只按长度下结论。
- 发现账户认证材料后，明确用户名/RID、摘要输入与格式，再选择兼容工具离线验证。候选口令必须在本题的下游资源验证，不能由字典命中直接宣布得到 flag。
- 随机外观、固定尺寸的二进制可能是 VeraCrypt/TrueCrypt 加密卷，通常没有可识别魔数。核对卷尺寸、口令线索及格式；成功解密后继续检查分区/文件系统（如 FAT），提取实际文件并验证内容。

## 彩色/非标准条码
- 彩色条码（JAB Code 等）：颜色统计（PIL）→ 色相聚类（忽略过渡色）→ 瓦片分割 → 符号映射解码；生成/重编码用 zint，解码参考库 github.com/jabcode/jabcode（容器已预装在 /home/kali/tools/jabcode，zbarimg 对彩色条码无效）。
- APNG/透明图中的结构化数据：保留原始帧与合成前 RGBA，透明像素的 RGB/位平面仍可能带数据，不能只分析渲染图或主色。按块比较通道位、几何对称与通道接线假设，用字节精确匹配和最终 schema 校验淘汰猜测。

## 编码与脑洞
- 编码链一层层剥：Base64/32/58/85、Hex、URL、Morse、培根、键盘坐标、与文本语义矛盾时优先怀疑编码而非加密。
- 音频：用 Python（`wave` / FFT 脚本）做频谱与振幅分析、提取摩斯节奏或尾部隐写，不要依赖 GUI 工具。
- 文档：PDF 的对象流、Office 的宏（olevba）与批注、LSB 于 SVG 的 xml。

## 常见坑
- 工具输出为空不等于没东西：换工具或版本（zsteg 对 PNG/BMP 的差异、binwalk -e 失败时手动 dd）。
- 大文件先抽样分析（头部+尾部+熵值分布），不要全量扫描等死。
- 题面文字本身就是线索：诗、数字串、日期都可能是密钥或表。
