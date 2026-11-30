# Crypto 技法要点

## 侦察
- 先识别算法与参数来源：附件里的 pem/十六进制、脚本里的常数（e、模数位数、曲线名）。
- RSA 题第一步永远是收集 n/e/c/p/q/q_n 的关系；对称题先看 IV 拼接方式与块结构。

## 经典路径
- RSA：小 e 无填充直接用 `gmpy2.iroot` 开方；n 可分解试小素数/费马（p、q 相近）/Pollard rho；共模、Wiener、d/dp 泄漏各有现成公式；容器内已预装 `pycryptodome`、`gmpy2`、`sympy`、`z3`。
- 对称：ECB 模式想分组重排；CBC 想比特翻转与 padding oracle；流密码想 nonce 重用异或。
- 哈希：长度扩展先确认是 Merkle-Damgård 结构（MD5/SHA1/SHA256 都适用）。
- 格密码/椭圆曲线超纲题：找 sage；没有 sage 就用 python 的 sympy 手搓，别死磕。

## 常见坑
- yafu/sympy 分解大数会卡死：n 超过 1024 bit 且 factordb 没有记录时，大概率考点不在分解，回头找题目给的额外条件。
- 密文解码先试 hex → base64 → 字节逐层剥，flag 格式本身（如前缀花括号）常是校验手段。
- 随机数题先查熵源：time/random/srand 固定种子在 CTF 里是常见病。
