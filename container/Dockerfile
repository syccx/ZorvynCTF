FROM --platform=amd64 kalilinux/kali-rolling:latest

ARG GH_PROXY=""
ARG NPM_REGISTRY="https://registry.npmmirror.com"
ARG PYPI_MIRROR="https://mirrors.aliyun.com/pypi/simple"

# 镜像源固定到阿里云：kali 官方重定向器随机分流到坏节点（tuna 403 / neusoft DNS
# 失败），USTC 在 2026-11-16 大规模断连（Unable to connect），阿里云实测 200/0.3s。
# 注意：基础镜像的源在 /etc/apt/sources.list.d/kali.sources（deb822 格式），
# 只覆盖 /etc/apt/sources.list 不够——必须删掉它，否则 apt 双源并用仍会分流。
RUN rm -f /etc/apt/sources.list.d/kali.sources && \
    echo "deb http://mirrors.aliyun.com/kali kali-rolling main contrib non-free non-free-firmware" > /etc/apt/sources.list && \
    apt -o Acquire::Retries=5 update

RUN set -eu; \
    installed=0; \
    for i in 1 2 3 4 5; do \
      if rm -rf /var/cache/apt/archives/partial /var/lib/apt/lists/partial && \
         mkdir -p /var/cache/apt/archives/partial /var/lib/apt/lists/partial && \
         apt -o Acquire::Retries=5 -y --fix-missing install kali-linux-headless; then \
        installed=1; \
        break; \
      fi; \
      echo "retry $i/5: kali-linux-headless install failed" >&2; \
      sleep 10; \
    done; \
    if [ "$installed" -ne 1 ]; then \
      echo "kali-linux-headless installation failed after 5 attempts" >&2; \
      exit 1; \
    fi; \
    apt clean; \
    rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb

RUN useradd -m -s /bin/bash kali && \
    echo "kali ALL=(ALL) NOPASSWD:ALL" >> /etc/sudoers

# Render supplied terminal evidence excerpts; pin both release and architecture hash.
RUN set -eu; \
    apt-get -o Acquire::Retries=5 update; \
    apt-get -o Acquire::Retries=5 install -y --no-install-recommends curl ca-certificates fonts-wqy-zenhei; \
    case "$(uname -m)" in \
      x86_64) freeze_arch=x86_64; freeze_sha=012fdbdd16c0c19570f9052aac34d16d93d7d0d3b565b05374cc59492f53539b ;; \
      aarch64|arm64) freeze_arch=arm64; freeze_sha=ba1164c2e6d573af32df13ddc5868f7cdfc8b9992f26f53695787ca5f4274023 ;; \
      *) echo "unsupported freeze architecture" >&2; exit 1 ;; \
    esac; \
    freeze_tmp=$(mktemp -d); \
    curl -fL --retry 3 --connect-timeout 15 --max-time 180 \
      "https://github.com/charmbracelet/freeze/releases/download/v0.2.2/freeze_0.2.2_Linux_${freeze_arch}.tar.gz" -o "$freeze_tmp/freeze.tar.gz"; \
    echo "$freeze_sha  $freeze_tmp/freeze.tar.gz" | sha256sum -c -; \
    tar -xzf "$freeze_tmp/freeze.tar.gz" -C "$freeze_tmp"; \
    freeze_bin=$(find "$freeze_tmp" -maxdepth 2 -type f -name freeze | head -n 1); \
    test -n "$freeze_bin"; \
    install -m 0755 "$freeze_bin" /usr/local/bin/freeze; \
    rm -rf "$freeze_tmp" /var/lib/apt/lists/*
USER kali

RUN sudo apt -o Acquire::Retries=5 update && \
    sudo apt -o Acquire::Retries=5 install -y bsdextrautils npm jq iputils-ping sshpass ncat rlwrap \
    cmake build-essential \
    bloodyad coercer enum4linux-ng pwncat chisel-common-binaries \
    dirsearch yq krb5-user gitleaks naabu nikto netexec adb \
    python3-unicorn python3-pwntools && \
    # pwntools 走 apt 的 python3-pwntools（4.15）：pip 装 unicorn 在 kali-rolling
    # 新工具链上源码编译必炸（PROT_NONE undeclared，第 8 次），pwntools 的 pin
    # 又排除 apt 的 2.1.4（第 9 次），--no-build-isolation/老版 unicorn 均不可行
    # ——apt 一把全装是唯一稳路（2026-11-16 实测）。pymongo 无 apt 包，仍走 pip。
    pip3 install --no-cache-dir -i "${PYPI_MIRROR}" pymongo --break-system-packages && \
    sudo npm install -g --registry="${NPM_REGISTRY}" @playwright/cli@latest && \
    sudo npm cache clean --force && \
    cd /tmp && PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright playwright-cli install && \
    sudo apt clean && \
    sudo rm -rf /var/lib/apt/lists/*

# ---- 条码/编码/固件工具链（2026-11-07 鲲鹏杯「奇怪的字母」教训：agent 推理
# 全对却卡在现装 zint——apt 无包、源码编译无 cmake，12 分钟烧在装环境上）----
# 注：foremost 已从 kali-rolling 源移除（binwalk -e 可替代其恢复功能）
# cmake/build-essential 已并入第 5 层（清空 lists 后二次 update 遇网络抖动
# 会报 no installation candidate，2026-11-16 第 7 次构建实测）。
RUN sudo apt -o Acquire::Retries=5 update && \
    sudo apt -o Acquire::Retries=5 install -y libpng-dev binwalk \
                        zbar-tools qrencode && \
    sudo apt clean && \
    sudo rm -rf /var/lib/apt/lists/*

# zint（含 JAB Code 彩色条码支持）不在 Debian/Kali 仓库，源码编译
# （GitHub 无 release 资产，用 tag 源码包）
RUN cd /tmp && \
    wget -q "https://github.com/zint/zint/archive/refs/tags/2.16.0.tar.gz" -O zint.tar.gz && \
    tar -xzf zint.tar.gz && cd zint-2.16.0 && mkdir build && cd build && \
    cmake .. -DCMAKE_BUILD_TYPE=Release && make -j"$(nproc)" && \
    sudo make install && sudo ldconfig && \
    cd /tmp && rm -rf zint* && \
    sudo gem install zsteg

# JAB Code 官方参考库（含 testdata 样图），AGENTS.md 里指了路径
RUN git clone --depth=1 https://github.com/jabcode/jabcode /home/kali/tools/jabcode

RUN cd /tmp && \
    wget -q "https://github.com/projectdiscovery/katana/releases/download/v1.5.0/katana_1.5.0_linux_amd64.zip" -O katana.zip && \
    wget -q "https://gh-proxy.com/https://github.com/projectdiscovery/nuclei/releases/download/v3.7.1/nuclei_3.7.1_linux_amd64.zip" -O nuclei.zip && \
    wget -q "https://gh-proxy.com/https://github.com/hahwul/dalfox/releases/download/v2.12.0/dalfox-linux-amd64.tar.gz" -O dalfox.tar.gz && \
    wget -q "https://gh-proxy.com/https://github.com/BishopFox/cloudfox/releases/download/v2.0.1/cloudfox-linux-amd64.zip" -O cloudfox.zip && \
    wget -q "https://gh-proxy.com/https://github.com/ropnop/kerbrute/releases/download/v1.0.3/kerbrute_linux_amd64" -O kerbrute && \
    git clone --depth 1 "https://github.com/projectdiscovery/nuclei-templates.git" /home/kali/.local/nuclei-templates && \
    unzip -q katana.zip katana && sudo mv katana /usr/local/bin/ && \
    unzip -q nuclei.zip nuclei && sudo mv nuclei /usr/local/bin/ && \
    tar -xzf dalfox.tar.gz && sudo mv dalfox-linux-amd64 /usr/local/bin/dalfox && \
    unzip -q cloudfox.zip cloudfox/cloudfox && sudo mv cloudfox/cloudfox /usr/local/bin/ && \
    sudo cp kerbrute /usr/local/bin/ && \
    nuclei -ut && \
    sudo rm -rf /tmp/*

RUN mkdir -p /home/kali/knowledges && cd /home/kali/knowledges && \
    git clone --depth=1 https://github.com/swisskyrepo/PayloadsAllTheThings.git && \
    git clone --depth=1 https://github.com/swisskyrepo/InternalAllTheThings.git && \
    git clone --depth=1 https://github.com/HackTricks-wiki/hacktricks.git && \
    git clone --depth=1 https://github.com/HackTricks-wiki/hacktricks-cloud.git && \
    find /home/kali/knowledges -name ".git" -type d -prune -exec rm -rf {} +

RUN mkdir -p /home/kali/tools && cd /home/kali/tools && \
    wget -q "${GH_PROXY}https://github.com/frohoff/ysoserial/releases/download/v0.0.6/ysoserial-all.jar" -O ysoserial.jar && \
    git clone --depth=1 https://github.com/ticarpi/jwt_tool.git && \
    cd jwt_tool && pip3 install --no-cache-dir -i "${PYPI_MIRROR}" -r requirements.txt --break-system-packages && \
    cd /home/kali/tools && git clone --depth=1 https://github.com/IOActive/jdwp-shellifier.git && \
    find /home/kali/tools -name ".git" -type d -prune -exec rm -rf {} +

RUN mkdir -p /home/kali/pocs && cd /home/kali/pocs && \
    git clone --depth=1 https://github.com/iSee857/CVE-PoC.git && \
    git clone --depth=1 https://github.com/zhzyker/exphub.git && \
    git clone --depth=1 https://github.com/passwa11/2023Hvv_.git && \
    git clone --depth=1 https://github.com/Threekiii/Awesome-POC.git && \
    git clone --depth=1 https://github.com/vulhub/vulhub.git && \
    find /home/kali/pocs -name ".git" -type d -prune -exec rm -rf {} +

RUN cd /tmp && \
    wget -q "${GH_PROXY}https://github.com/BurntSushi/ripgrep/releases/download/15.1.0/ripgrep_15.1.0-1_amd64.deb" -O ripgrep.deb && \
    wget -q "${GH_PROXY}https://github.com/sharkdp/fd/releases/download/v10.4.2/fd_10.4.2_amd64.deb" -O fd.deb && \
    sudo apt install ./ripgrep.deb ./fd.deb && \
    sudo rm -rf /tmp/* && \
    sudo apt clean && \
    sudo rm -rf /var/lib/apt/lists/*
    
RUN pip3 install --no-cache-dir -i "${PYPI_MIRROR}" tccli awscli --break-system-packages && \
    sudo bash -c "$(curl -fsSL https://aliyuncli.alicdn.com/install.sh)"

RUN sudo npm install -g --registry="${NPM_REGISTRY}" \
        @openai/codex@0.118.0 \
        @anthropic-ai/claude-code@2.1.98 \
        @mariozechner/pi-coding-agent@0.73.0 && \
    sudo npm cache clean --force

RUN sudo chmod +x /usr/local/bin/kerbrute
RUN mkdir -p /home/kali/.config/nuclei && \
    echo >> /home/kali/.config/nuclei/config.yaml && \
    echo "disable-update-check: true" >> /home/kali/.config/nuclei/config.yaml && \
    echo "update-template-dir: /home/kali/.local/nuclei-templates" >> /home/kali/.config/nuclei/config.yaml && \
    rm -rf /home/kali/nuclei-templates
RUN sudo rm -rf /usr/lib/llvm-*/build && \
    sudo chmod o+rx /usr/lib/mysql/plugin/auth_pam_tool_dir /etc/ssl/private
RUN printf '%s\n' 'PS1="${PS1%\\n*} \[\033[0;36m\]\D{%y-%m-%d} - \t\[\033[;32m\]\n${PS1##*\\n}"' >> /home/kali/.bashrc && \
    mkdir -p /home/kali/workspace && cd /home/kali/workspace && git init
ENV TZ=Asia/Shanghai
ENV PLAYWRIGHT_MCP_BROWSER=chromium
ENV CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
ENV PYTHONUNBUFFERED=1

COPY --chmod=0755 ./bin/ctf-recon /usr/local/bin/ctf-recon
COPY --chmod=0755 ./bin/ctf-decompile /usr/local/bin/ctf-decompile
COPY --chmod=0755 ./bin/ctf-trace-search /usr/local/bin/ctf-trace-search
COPY --chmod=0755 ./bin/ctf-http-record /usr/local/bin/ctf-http-record
RUN sudo mkdir -p /usr/local/share/zorvyn && sudo chmod 0755 /usr/local/share/zorvyn
COPY --chmod=0644 ./bin/ghidra_export.py /usr/local/share/zorvyn/ghidra_export.py
COPY --chown=kali:kali ./.agents /home/kali/workspace/.agents
COPY --chown=kali:kali ./.agents /home/kali/workspace/.claude
COPY --chown=kali:kali ./AGENTS.md /home/kali/workspace/AGENTS.md
COPY --chown=kali:kali ./AGENTS.md /home/kali/workspace/CLAUDE.md

WORKDIR /home/kali/workspace
