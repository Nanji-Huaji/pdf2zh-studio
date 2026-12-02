# 对页 · PDF2ZH Studio

对页是一个自托管的中文 PDF 翻译工作台。把论文拖进浏览器，选好页码和语言，就可以关掉标签页，稍后回来对照原文阅读或下载双语 PDF。翻译和排版由服务器上已有的 **pdf2zh2（PDFMathTranslate-next）** 完成。前端使用原生 HTML、CSS 和 JavaScript，部署时无需构建。

## 工作台能做什么

- **翻译一篇或一批论文**。支持拖入多份 PDF，每份最大 200 MB。按提交顺序处理，可指定 `1-3,5` 这样的页码范围，输出纯译文、双语 PDF 或两者。
- **对照阅读**。在浏览器里同步翻看原文和译文，也可以下载左右并排或原译文交替排版的双语 PDF。任务记录支持搜索、取消、重试和查看本次参数。
- **保存个人参数**。38 项设置按引擎显示，包括模型、并发数、术语 CSV、字体、表格和公式识别。未修改的选项沿用引擎配置，保存的修改用于本账号之后提交的任务。
- **沿用已有账号**。对页可读取原版 WebUI 使用的账号文件，每个用户分别拥有自己的任务、译文和设置。

## 它怎样接入 pdf2zh2

```mermaid
flowchart LR
    B["本机浏览器"] -->|SSH 端口转发| S["Linux 服务器上的 FastAPI 任务队列"]
    S -->|docker cp 和 docker exec| W["容器内的 pdf2zh2 工作进程"]
    W -->|待译文本| T["已配置的翻译服务"]
    W -->|翻译进度和输出文件| S
```

每个任务在现有容器中启动一个工作进程，读取容器内的翻译配置，调用 `pdf2zh_next.high_level.do_translate_async_stream`。服务把进度显示到网页，并把生成的 PDF 和可选的术语表取回服务器。模型、翻译缓存和服务商密钥都由原引擎管理。当前工作台支持 DeepSeek、OpenAI、Bing，并依据 pdf2zh2 的 `enabled_services` 显示选项。已验证的组合为 **pdf2zh-next 2.8.2 + BabelDOC 0.5.23**。[上游 Python API 文档](https://github.com/PDFMathTranslate-next/PDFMathTranslate-next/blob/v2.8.2/docs/zh/advanced/API/python.md)

## 在 Linux 服务器上安装

### 1. 确认翻译容器可用

使用平时管理 pdf2zh2 的服务器账号执行下面的命令。将 `pdfmathtranslate` 换成实际容器名。这个账号需要能运行 `docker exec` 和 `docker cp`。建议先在原版 WebUI 里用准备接入的引擎成功翻译一页。首次安装引擎可参考[上游 Docker 安装说明](https://github.com/PDFMathTranslate-next/PDFMathTranslate-next/blob/v2.8.2/docs/zh/getting-started/INSTALLATION_docker.md)。

```bash
docker ps --format '{{.Names}}'
docker exec pdfmathtranslate python -c 'from importlib.metadata import version; from pdf2zh_next.high_level import do_translate_async_stream; print(version("pdf2zh-next"))'
```

### 2. 安装工作台依赖

在容器所在的**宿主机**执行。下面使用 Python 3.12，启动脚本还需要 Bash、`curl` 和 `flock`。

```bash
mkdir -p "$HOME/code"
git clone https://github.com/Nanji-Huaji/pdf2zh-studio.git "$HOME/code/pdf2zh-studio"
cd "$HOME/code/pdf2zh-studio"
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### 3. 指定账号文件和引擎配置

默认容器名是 `pdfmathtranslate`。工作台在**宿主机**读取 `~/pdfmathtranslate-auth.txt` 验证登录，在**容器内**优先使用 `/app/config.toml` 作为显式配置文件。如果该路径没有文件，就让 pdf2zh2 按自身规则加载环境变量和默认配置。翻译服务的密钥填在原引擎配置中。

已有 Gradio 账号文件时，直接使用它在宿主机上的路径。首次创建时，将文件权限设为 `600`，用编辑器按每行一组 `用户名,密码` 填写，使用英文逗号。修改账号文件后，用户需要重新登录。

如果路径和容器名都采用默认值，可以直接进入第 4 步。需要调整时，在宿主机的 `~/.config/pdf2zh-studio/server.env` 中写入实际使用的项目。该文件采用 Bash 变量赋值语法，首次启动、通过 SSH 唤起服务时都会读取。例如下列实例使用名为 `paper-translator` 的容器和自定义 TOML 路径。

```bash
STUDIO_CONTAINER=paper-translator
STUDIO_AUTH_FILE="$HOME/.config/pdf2zh/accounts.txt"
STUDIO_ENGINE_CONFIG=/config/translator.toml
```

| 配置项 | 所在位置和用途 |
| --- | --- |
| `STUDIO_CONTAINER` | 宿主机上的 Docker 容器名，默认 `pdfmathtranslate`。 |
| `STUDIO_AUTH_FILE` | 宿主机上可读的账号文件，默认 `~/pdfmathtranslate-auth.txt`。 |
| `STUDIO_ENGINE_CONFIG` | **容器内**可读的 TOML 绝对路径。原版通过 `--config-file` 使用了其他路径时，在这里填同一路径。 |
| `STUDIO_PYTHON` | 宿主机上运行 FastAPI 的 Python。默认优先使用仓库的 `.venv/bin/python`，也可指向已有环境。 |
| `STUDIO_STATE` | 宿主机存放任务、会话和套接字的目录，默认 `~/.local/state/pdf2zh-studio`。 |

### 4. 启动并检查服务

```bash
cd "$HOME/code/pdf2zh-studio"
socket_path="$(bash ./serve.sh)"
curl --noproxy '*' --unix-socket "$socket_path" http://localhost/api/health
```

返回 `{"service":"pdf2zh-studio"}` 表示工作台已启动。脚本会复用正在运行的实例。任务和 PDF 位于状态目录的 `tasks/`，服务日志在 `server.log`。变更 `server.env` 后，待队列空闲再重启工作台进程，新配置会在启动时生效。

## 从自己的电脑访问

以下示例用 `pdf2zh-server` 表示你平时能用 `ssh` 登录的主机名或别名。

**macOS** 可以在本机克隆同一仓库，运行启动器。若 SSH 别名恰好是 `pdf2zh-server`，也可以直接在 Finder 里双击 `打开对页.command`。

```bash
git clone https://github.com/Nanji-Huaji/pdf2zh-studio.git
cd pdf2zh-studio
STUDIO_SSH_HOST=pdf2zh-server ./打开对页.command
```

启动器会连接服务器上的 `~/code/pdf2zh-studio/serve.sh`，建立隧道并打开浏览器。希望双击时使用别的主机，可以把实际 SSH 别名单独写成一行，存入本机的 `~/.config/pdf2zh-studio/ssh-host`。变量 `STUDIO_SSH_HOST` 可临时覆盖该值，`STUDIO_PORT` 可更改本地端口，默认为 `7862`。

**使用 OpenSSH 手动连接**时，在本机终端运行下面两行，保持终端开启，然后访问 [http://127.0.0.1:7862](http://127.0.0.1:7862)。服务器通过账户私有目录中的 Unix 套接字提供服务，本地转发只监听回环地址。

```bash
socket_path="$(ssh pdf2zh-server 'bash ~/code/pdf2zh-studio/serve.sh')"
ssh -N -o ExitOnForwardFailure=yes -L "127.0.0.1:7862:${socket_path}" pdf2zh-server
```

**验证第一次翻译**。用账号文件中的账号登录，点「试用示例」，选择「仅第一页」和「两种都要」，再点「开始翻译」。任务完成后从「任务记录」打开阅读器，检查原译对照并下载 PDF。若登录成功但页面提示引擎未连接，先检查 `STUDIO_CONTAINER` 是否与 `docker ps` 一致，再检查 `STUDIO_ENGINE_CONFIG` 是否指向容器内可读的文件。

## 从已有 HTTPS 域名访问

在宿主机的 `~/.config/pdf2zh-studio/server.env` 中设置 `STUDIO_PUBLIC_ORIGIN=https://translate.example.com`，换成浏览器实际使用的完整 HTTPS 来源。反向代理终止 TLS，向工作台转发整条路径并保留原始 `Host`。如果代理会把 `Host` 改写成内部主机名，可以在 `STUDIO_PROXY_HOSTS` 中填写这个名称，多个名称用英文逗号隔开。网页登录继续使用同一份账号文件，HTTPS 入口会设置 Secure 会话 Cookie。

仓库提供 Linux 用户级 systemd 单元。它们让域名和 SSH 启动器共用同一个任务队列，默认将 `127.0.0.1:7861` 转到工作台的 Unix 套接字。以下命令适用于默认源码和状态路径，且该端口已腾出的部署。切换已运行的手动实例时，先待队列空闲并停止该实例，再交由 systemd 启动。

```bash
mkdir -p "$HOME/.config/systemd/user"
cp "$HOME/code/pdf2zh-studio"/deploy/systemd/* "$HOME/.config/systemd/user/"
loginctl enable-linger "$(id -un)"
systemctl --user daemon-reload
systemctl --user enable --now pdf2zh-studio.service pdf2zh-studio-http.socket
curl --noproxy '*' http://127.0.0.1:7861/api/health
```

把域名的代理上游指向这个 HTTP 端口。反向代理在另一台机器上时，可以用 `systemctl --user edit pdf2zh-studio-http.socket` 在 `[Socket]` 段先用空的 `ListenStream=` 清除默认值，再指定代理能访问的内网地址和端口。重启 socket 后，从域名访问 `/api/health` 应返回 `{"service":"pdf2zh-studio"}`，访问首页应进入登录页。若原来的 Docker 容器已占用目标端口，切换时需保留其配置、挂载和缓存，并在工作台中指定可用的引擎容器。
