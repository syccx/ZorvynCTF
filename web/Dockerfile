# syntax=docker/dockerfile:1

ARG NODE_IMAGE=node:22-alpine

# ---------- base: 共享 pnpm 安装层 ----------
FROM ${NODE_IMAGE} AS base
ARG NPM_REGISTRY=https://registry.npmmirror.com
WORKDIR /web
RUN npm install -g pnpm@10 --registry=${NPM_REGISTRY} && npm cache clean --force

# ---------- deps: 安装依赖 ----------
FROM base AS deps
ARG NPM_REGISTRY=https://registry.npmmirror.com
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile --registry=${NPM_REGISTRY}

# ---------- builder: 构建 standalone 产物 ----------
FROM base AS builder
COPY --from=deps /web/node_modules ./node_modules
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
# 构建期占位值，运行期由 ZORVYN_SERVER_URL 覆盖（BFF 在请求时读取）
ENV ZORVYN_SERVER_URL=http://zorvyn-server:8000
# Linux 容器内启用 standalone 产物（Windows 本机构建受 symlink 权限限制不开）
ENV NEXT_STANDALONE=1
RUN pnpm build

# ---------- runner: 最小运行镜像 ----------
FROM ${NODE_IMAGE} AS runner
WORKDIR /web
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    ZORVYN_SERVER_URL=http://zorvyn-server:8000

RUN addgroup -S nextjs && adduser -S nextjs -G nextjs

COPY --from=builder --chown=nextjs:nextjs /web/.next/standalone ./
COPY --from=builder --chown=nextjs:nextjs /web/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nextjs /web/public ./public

USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]
