# zq-platform

## 🏗️ 技术栈

### 后端技术

**FastAPI 后端 (backend-fastapi)**
- **核心框架**: FastAPI 0.115+
- **ORM**: SQLAlchemy 2.0+ (异步)
- **数据库**: PostgreSQL 16+
- **迁移**: Alembic
- **认证**: JWT
- **缓存**: Redis
- **Python**: 3.12+

### 前端技术

- **核心框架**: Vue 3.x
- **构建工具**: Vite 5.x
- **UI 组件库**: Element Plus
- **状态管理**: Pinia
- **路由**: Vue Router
- **HTTP 客户端**: Axios
- **工具库**: VueUse, dayjs, lodash-es
- **代码规范**: ESLint, Prettier, Stylelint
- **包管理**: pnpm 10.14.0
- **Monorepo**: Turbo

## 📁 项目结构

```
zq-platform/
├── backend-fastapi/         # FastAPI 后端（推荐）
│   ├── app/                # 核心应用模块
│   ├── core/               # 核心业务模块
│   │   ├── auth/           # 认证授权
│   │   ├── user/           # 用户管理
│   │   ├── role/           # 角色管理
│   │   ├── permission/     # 权限管理
│   │   ├── dept/           # 部门管理
│   │   ├── post/           # 岗位管理
│   │   ├── menu/           # 菜单管理
│   │   ├── login_log/      # 登录日志
│   │   ├── oauth/          # OAuth 登录
│   │   ├── env_machine/    # 执行机管理
│   │   ├── feature_analysis/ # 特性分析
│   │   ├── issues_analysis/  # 问题分析
│   │   ├── performance_monitor/ # 性能监控
│   │   └── websocket/      # WebSocket 支持
│   ├── scripts/            # 工具脚本
│   │   ├── dumpdata.py     # 数据导出
│   │   ├── loaddata.py     # 数据导入
│   │   ├── init_all_menus.py  # 统一菜单初始化（清空并重建所有菜单）
│   │   ├── init_performance_monitor_menus.py  # 性能监控菜单初始化
│   │   ├── init_scheduler_jobs.py   # 初始化定时任务数据
│   │   └── merge_extra_message.py  # 合并设备扩展信息中相同的标签配置
│   ├── alembic/            # 数据库迁移
│   ├── env/                # 环境配置
│   ├── requirements.txt    # Python 依赖
│   └── main.py            # 应用入口
│
└── web/                    # Vue 前端 (Monorepo)
    ├── apps/
    │   └── web-ele/        # Element Plus 版本主应用
    │       ├── src/
    │       │   ├── api/    # API 接口
    │       │   ├── views/  # 页面组件
    │       │   ├── router/ # 路由配置
    │       │   └── store/  # 状态管理
    │       └── package.json
    ├── packages/           # 共享包
    │   ├── @core/          # 核心包
    │   ├── effects/        # 副作用包
    │   ├── hooks/          # Hooks
    │   ├── icons/          # 图标
    │   ├── locales/        # 国际化
    │   ├── stores/         # 状态管理
    │   └── utils/          # 工具函数
    ├── internal/           # 内部工具
    └── package.json        # 根配置
```

#### FastAPI 后端（推荐用于高性能场景）

1. **进入 FastAPI 目录**
```bash
cd zq-platform/backend-fastapi
```

2. **创建虚拟环境**
```bash
conda create -n zq-fastapi python=3.12
conda activate zq-fastapi
```

3. **安装依赖**
```bash
pip install -r requirements.txt
```

4. **配置环境变量**
```bash
cp env/example.env env/dev.env
# 编辑 env/dev.env 配置数据库连接
```

5. **数据库迁移**
```bash
alembic revision --autogenerate -m "init tables"
alembic upgrade head

# 导入初始数据（可选）
python scripts/loaddata.py db_init.json
```

6. **初始化菜单和定时任务数据（可选）**
```bash
# 方式一：统一初始化所有菜单（清空并重建）
python scripts/init_all_menus.py

# 方式二：单独初始化性能监控菜单
python scripts/init_performance_monitor_menus.py  # 性能监控菜单

# 初始化定时任务数据（设备离线检测、报告分析清理、日志清理等）
python scripts/init_scheduler_jobs.py
```

7. **性能监控模块部署（首次）**
```bash
# 创建数据库表
alembic revision --autogenerate -m "add performance_monitor tables"
alembic upgrade head

# 初始化菜单（两种方式）
# 方式一：统一初始化所有菜单（清空并重建）
python scripts/init_all_menus.py

# 方式二：仅初始化性能监控菜单（不影响其他菜单）
python scripts/init_performance_monitor_menus.py
```

8. **启动服务**
```bash
python main.py
# 或
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

9. **访问 API 文档**
- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

### 前端安装

1. **进入前端目录**
```bash
cd zq-platform/web
```

2. **安装依赖**
```bash
pnpm install
```

3. **配置环境变量**
```bash
cd apps/web-ele
cp .env.development .env
# 编辑 .env 文件，配置后端 API 地址
```

4. **启动开发服务器**
```bash
# 在 web 根目录下
pnpm dev
```

5. **构建生产版本**
```bash
pnpm build:ele
```

## 📝 默认账号

初始化数据后，可使用以下账号登录：

- 账号: `superadmin`
- 密码: 请查看 `123456` 或联系管理员

## 🔧 主要功能模块

### 系统管理
- **用户管理**: 用户的增删改查、密码重置、状态管理
- **角色管理**: 角色权限分配、数据权限控制
- **权限管理**: 接口权限、按钮权限细粒度控制
- **部门管理**: 树形部门结构管理
- **岗位管理**: 岗位信息维护
- **菜单管理**: 动态菜单配置、路由管理

### 设备管理
- **执行机管理**: 设备资源池、调度与状态监控
- **多命名空间支持**: Gamma、APP、AV、公共设备、手工使用

### 分析功能
- **特性分析**: 特性跟踪与分析
- **问题分析**: 问题跟踪与分析

### 性能监控
- **实时监控**: Windows 设备 CPU/GPU/内存实时曲线图
- **进程跟踪**: 目标进程性能采集、TOP10 排行
- **版本对比**: 多版本性能数据对比、区间标签、数据摘要

### 系统日志
- **登录日志**: 用户登录记录、IP 地理位置

## 🔐 API 文档

**FastAPI 后端**
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`
- 外部免鉴权接口清单与调用示例: [docs/external-api.md](docs/external-api.md)

## 🛠️ 开发指南

### 后端开发

1. **添加新模块**
   - 在 `core/` 或创建新 app
   - 定义 models、schemas、services、api
   - 在 router 中注册路由

2. **API 开发规范**
   - 统一返回格式
   - 异常处理
   - 权限验证

### 前端开发

1. **添加新页面**
   - 在 `src/views/` 创建页面组件
   - 在 `src/router/routes/modules/` 添加路由
   - 在 `src/api/` 添加接口定义

2. **组件开发规范**
   - 使用 Element Plus 组件
   - 优先使用 Tailwind CSS
   - 支持暗黑模式
   - 图标从 `@vben/icons` 导入

## 📦 Docker 部署

### 快速启动

```bash
# 构建并启动所有服务
docker-compose up -d --build

# 查看运行状态
docker-compose ps

# 查看日志
docker-compose logs -f
```

### 配置文件

| 文件 | 说明 |
|------|------|
| `.env` | Docker Compose 环境变量配置（数据库、Redis、JWT密钥等） |
| `docker-compose.yml` | Docker 服务编排配置 |
| `backend-fastapi/Dockerfile` | 后端镜像构建配置 |
| `web/scripts/deploy/Dockerfile` | 前端镜像构建配置 |
| `web/scripts/deploy/nginx.conf` | Nginx 反向代理配置 |

### 环境变量配置

修改 `.env` 文件配置生产环境参数：

```bash
# 环境标识
ENV=prod
DEBUG=false

# Worker 数量（建议 2-4 * CPU核数）
WORKERS=1

# JWT 密钥（必须修改）
JWT_SECRET_KEY=your-secret-key

# 数据库配置
DB_HOST=192.168.0.99
DB_PORT=5432
DB_USER=superset
DB_PASSWORD=superset
DB_NAME=fastapi_db

# Redis 配置
REDIS_HOST=192.168.0.99
REDIS_PORT=6379
REDIS_DB=0

# 测试报告外部访问地址（根据实际部署地址修改）
TEST_REPORT_EXTERNAL_BASE_URL=http://your-domain:8000
```

### 代码更新流程

#### 后端更新（代码外挂，无需重新构建镜像）

```bash
# 1. 修改后端代码后，重启容器即可
docker-compose restart backend

# 2. 查看重启日志
docker-compose logs -f backend
```

#### 设备扩展信息合并（升级到支持「多标签共用配置」的版本后，每个环境执行一次）

多个标签使用同一份账号配置时，扩展信息的 key 可以写成逗号分隔的多个标签
（如 `"windows_a,windows_b,windows_c": {...}`），不必每个标签重复存一份。历史数据用脚本合并：

```bash
cd backend-fastapi
python scripts/merge_extra_message.py          # 预览，不写库
python scripts/merge_extra_message.py --apply  # 执行合并，写库前自动备份到 scripts/backups/
python scripts/merge_extra_message.py --restore scripts/backups/xxx.json   # 需要时按备份恢复
```

- 脚本幂等，只合并内容完全相同的标签配置；同一标签存在不同配置的设备会跳过并提示，需人工处理
- **先重启后端加载新代码，再执行合并**：旧版后端读不懂合并后的多标签 key

#### 前端更新（构建产物外挂，无需重新构建镜像）

```bash
# 1. 进入前端目录构建
cd web
pnpm build

# 2. 重启 frontend 容器（秒级完成）
cd ..
docker-compose restart frontend
```

#### 镜像更新（依赖变更时需要）

当 `requirements.txt` 或 `package.json` 依赖变更时，需要重新构建镜像：

```bash
# 重新构建后端镜像
docker-compose build backend

# 重新构建前端镜像
docker-compose build frontend

# 重新构建所有镜像
docker-compose build --no-cache
```

### 常用命令

```bash
# 启动服务
docker-compose up -d

# 停止服务
docker-compose down

# 重启单个服务
docker-compose restart backend
docker-compose restart frontend

# 查看容器状态
docker-compose ps

# 查看日志
docker-compose logs -f backend
docker-compose logs -f frontend

# 进入容器
docker-compose exec backend bash
docker-compose exec frontend sh

# 清理构建缓存
docker builder prune -f
```

### 端口说明

| 服务 | 容器端口 | 外部端口 |
|------|----------|----------|
| frontend (nginx) | 8080 | 80 |
| backend (fastapi) | 8000 | 8000 |

### 访问地址

- 前端页面: http://localhost
- 后端 API: http://localhost:8000
- API 文档: http://localhost:8000/docs
