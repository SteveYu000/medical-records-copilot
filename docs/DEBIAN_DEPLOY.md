# Debian 虚拟机部署与测试

此方案适用于内存较小的开发虚拟机：后端使用 SQLite 和内联任务，前端由 Nginx 提供，服务由 systemd 管理。仅限虚构病例演示。正式身份认证、EMR 写回与生产数据库迁移仍未完成。

## 已验证环境

- Debian 13.7、Python 3.13、Nginx 1.26；虚拟机约 857 MiB 内存、7.4 GiB 系统盘。
- 前端在宿主机用 Node.js 24 编译后复制到虚拟机。虚拟机内运行 `python -m pytest -q`，5 项测试通过。
- `http://<虚拟机 IP>:8080` 可从宿主机访问；通过了健康检查、页面资源、虚构就诊、转写、临床事件审核、检查状态限制、候选词、草稿证据、质控与确认的接口测试。
- 本次未配置文本模型和语音识别 API，实际 AI 抽取与录音转写仍需服务商配置后验证。

## 安装

以下命令假设项目放在 `/opt/medical-records-copilot`，以有管理员权限的账户执行。

```bash
apt-get update
apt-get install -y python3.13-venv nginx curl
useradd --system --user-group --home-dir /var/lib/medical-records-copilot --create-home --shell /usr/sbin/nologin medicalcopilot
install -d -o medicalcopilot -g medicalcopilot -m 750 /var/lib/medical-records-copilot/audio
python3 -m venv /opt/medical-records-copilot/backend/.venv
PIP_NO_CACHE_DIR=1 /opt/medical-records-copilot/backend/.venv/bin/pip install -r /opt/medical-records-copilot/backend/requirements.txt
```

前端在有 Node.js 24 的机器上编译：

```bash
cd frontend
npm ci
npm run build
```

将 `frontend/dist` 复制到虚拟机的 `/opt/medical-records-copilot/frontend/dist`，然后执行 `chmod -R go-w /opt/medical-records-copilot`。项目源码和虚拟环境由 root 拥有，服务账户只需读取源码，并写入 `/var/lib/medical-records-copilot`。

## 配置服务

```bash
cp /opt/medical-records-copilot/deploy/debian/medical-records-copilot.env.example /etc/medical-records-copilot.env
chown root:medicalcopilot /etc/medical-records-copilot.env
chmod 640 /etc/medical-records-copilot.env
cp /opt/medical-records-copilot/deploy/debian/medical-records-copilot.service /etc/systemd/system/
cp /opt/medical-records-copilot/deploy/debian/nginx.conf /etc/nginx/sites-available/medical-records-copilot
ln -s /etc/nginx/sites-available/medical-records-copilot /etc/nginx/sites-enabled/medical-records-copilot
nginx -t
systemctl daemon-reload
systemctl enable --now medical-records-copilot
systemctl enable --now nginx
```

同源页面通过 Nginx 访问 `/api` 和 `/health`，无需跨域配置。若前端单独部署到另一个来源，请把它的来源地址加入 `APP_CORS_ORIGINS`。模型和 ASR 的密钥只应写入虚拟机的 `/etc/medical-records-copilot.env`，不要提交到 Git。

## 验证

```bash
cd /opt/medical-records-copilot/backend
./.venv/bin/python -m pytest -q
systemctl is-active medical-records-copilot
systemctl is-active nginx
curl -fsS http://127.0.0.1:8080/health
```

从宿主机访问 `http://<虚拟机 IP>:8080`，使用虚构患者编号体验流程。没有模型 API 时可手工添加有转写原文证据的事件；口述计划只能是 `planned`，不能直接写成 `ordered`。无模型密钥的草稿仅逐条复述已确认事件。

从宿主机运行 `python scripts/smoke_test.py http://<虚拟机 IP>:8080`，可以重跑部署冒烟测试。脚本会先确认服务处于演示模式，再写入一条虚构就诊记录。

这台小内存虚拟机使用上述轻量部署方式。仓库根目录的 Docker Compose 配置用于资源更充足的开发环境，本次未在虚拟机中运行该容器栈。
