import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Docker 镜像使用 standalone 产物（server.js + 最小 node_modules）。
  // Windows 本机构建无 symlink 权限时 standalone 复制会失败（EPERM），
  // 因此仅在 Dockerfile 中显式设置 NEXT_STANDALONE=1 时启用。
  output: process.env.NEXT_STANDALONE === "1" ? "standalone" : undefined,
  // 关闭开发模式左下角的 Next.js「N」悬浮调试按钮，界面更干净。
  devIndicators: false,
};

export default nextConfig;
