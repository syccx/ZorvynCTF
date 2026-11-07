# Misc 技法要点

## 附件先行
- 看文件头真实类型（file + hexdump 前 64 字节），扩展名经常撒谎。
- 图片：exiftool 元数据 → binwalk 嵌入文件 → steghide/zsteg（LSB）→ 长宽高篡改（GIF/PNG 的 IHDR）。
- 压缩包：伪加密（ZIP 的加密标志位、RAR 的头部标志）→ 爆破（archivehash）→ 已知明文攻击（crc32 碰撞对短内容）。
- 流量包：协议分层统计（Protocol 列排序），先看 DNS/HTTP 明文，再追 TCP 流，USB 键盘鼠标流量单独处理（hid 数据按 8 字节解析）。

## 彩色/非标准条码
- 彩色条码（JAB Code 等）：颜色统计（PIL）→ 色相聚类（忽略过渡色）→ 瓦片分割 → 符号映射解码；生成/重编码用 zint，解码参考库 github.com/jabcode/jabcode（容器已预装在 /home/kali/tools/jabcode，zbarimg 对彩色条码无效）。

## 编码与脑洞
- 编码链一层层剥：Base64/32/58/85、Hex、URL、Morse、培根、键盘坐标、与文本语义矛盾时优先怀疑编码而非加密。
- 音频：SSTV 用 RX-SSTV；频谱图直接看（Audacity）；摩斯电码听节奏。
- 文档：PDF 的对象流、Office 的宏（olevba）与批注、LSB 于 SVG 的 xml。

## 常见坑
- 工具输出为空不等于没东西：换工具或版本（zsteg 对 PNG/BMP 的差异、binwalk -e 失败时手动 dd）。
- 大文件先抽样分析（头部+尾部+熵值分布），不要全量扫描等死。
- 题面文字本身就是线索：诗、数字串、日期都可能是密钥或表。
