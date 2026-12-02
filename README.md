# 婚庆策划执行平台

策划师、新人、供应商三方协作完成婚礼方案的提案设计、预算审核、流程编排和现场执行调度，确保每个环节按时落地。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 婚礼方案 | `proposal` | 方案书 | 婚礼主题、场地类型、宾客规模 |
| 场地面审 | `venue` | 场地记录 | 场地名称、可用档期、容纳人数 |
| 供应商报价 | `vendor_quote` | 报价单 | 供应商名称、服务品类、单价明细 |
| 流程彩排 | `runway` | 彩排记录 | 彩排日期、参与人员、环节时长 |
| 费用管控 | `cost_control` | 支出记录 | 费用项目、预算额度、实际支出 |
| 宾客名册 | `guest_list` | 宾客信息 | 宾客姓名、关系分类、席位安排 |
| 仪式流程 | `ceremony_flow` | 流程环节 | 环节名称、预定时间、负责人选 |
| 餐饮桌次 | `catering` | 宴席方案 | 菜单套餐、桌数安排、忌口清单 |
| 布置工程 | `decoration` | 布置方案 | 设计效果、材料清单、搭建日期 |
| 礼服试穿 | `dress_fitting` | 试穿记录 | 礼服款式、尺码修改、试穿日期 |
| 妆发造型 | `makeup` | 造型方案 | 化妆师、发型设计、试妆日期 |
| 摄影录像 | `photo_video` | 拍摄计划 | 摄影师、拍摄清单、取景地点 |
| 演出节目 | `entertainment` | 节目单 | 节目类型、表演时长、演员名单 |
| 婚车调度 | `transport` | 车辆安排 | 车辆型号、司机安排、接送路线 |
| 应急预案 | `emergency` | 应急方案 | 风险场景、备选方案、联系人 |
| 排期统筹 | `rehearsal_schedule` | 时间节点 | 任务名称、开始时间、截止时间 |
| 合同管理 | `contract` | 服务合同 | 签约方、服务内容、合同金额 |
| 善后收尾 | `post_wedding` | 收尾记录 | 归还事项、结算金额、完成日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 场地进场规则（场地面审发布 · 婚车调度共用）

登记必填项原先在页面（`fields.slice(0, 3)`）和 API（各服务 `REQUIRED_FIELDS`）各写一遍，
卸车区这类“场地方临时要求”还会逼出第三处判断。重构后收拢为**一份可维护的业务定义**
`backend/app/entry_domain.py`：

- `FIELD_CATALOGS`：场地面审 / 婚车调度的字段、基线必填、规则受控字段、占位与说明；
  `venue.py` / `transport.py` 的 `LIST_FIELDS / REQUIRED_FIELDS` 由目录派生，
  页面通过 `GET /api/entry/definition/{module}` 读取同一份定义渲染必填标记。
- 规则以**不可变版本**保存在 SQLite `app_state` 表：`VR-1`（旧版，不要求卸车区）
  与 `VR-2`（`2026-12-02 14:00 +08:00` 起新受理车辆必填 `卸车区`，临时指定 `南区`）。
  场地方更新必填区域只追加新版本（`POST /api/entry/rules`），历史登记永久保留当时版本。
- 每次车辆登记生成受理号（`SL-YYYYMMDD-HHMM-序号`），回执 `ActionResult` 仍为
  `{ ok, message, entry }`，并附带 `receipt`（受理号 + 当时规则版本快照）与 `rule`。
- 时间开关可用请求头 `X-Business-Now: 2026-12-02T13:59:00+08:00` 或环境变量
  `WORKBENCH_NOW` 拨动业务时钟（默认上海时区真实时间），用于演练 13:59 / 14:00 切换。

### 13:59 旧单的两条合规出路

种子数据内置剧情车 `transport` id=4、受理号 `SL-20261202-1359-01`、车号 `粤A·W5201`，
13:59 按 VR-1 受理、状态待确认、未填卸车区。14:00 后在接待点排车确认时，
`TransportService` 对 `排车确认` 执行 `adjudicate_transport` 规则判定：

1. **续办许可（按旧规则办完）**：场地方 `POST /api/entry/permits`
   `{ "accept_no": "SL-20261202-1359-01" }` 签发按单许可（载明 VR-1），
   排车确认按许可版本核验，无需卸车区；
2. **留原号补报（按新规则补齐）**：司机 `POST /api/transport/4/supplement-area`
   `{ "area": "南区" }` 补报，原受理号与 `rule_version=VR-1` 不变，
   随后 `POST /api/transport/4/actions {"action":"排车确认"}` 成功。

未通过规则判定的排车确认返回 `ok:false` 且带 `verdict`（`can_enter / missing_fields /
required_area / basis`），车辆状态不变；没有有效登记或规则缺口的车不能确认进场。
司机补报接口只能写 `卸车区`，没有任何修改规则版本的路径。

### 断线恢复与幂等

- 登记请求可带 `idempotency_key`（页面每次打开表单生成一个）或 `accept_no`；
  重复提交命中同一幂等键 / 受理号时返回原回执（`replay:true`），不新建车辆。
- `GET /api/entry/acceptance/{accept_no}` 返回恢复对账：是否成功、
  `vehicle_count` 与去重 `plate_numbers`（该受理号最后对应几个车号）、许可与判定。
- `GET /api/entry/scenario` 一次性返回剧情车的当前判定与两条办理路径。

### 相关接口

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/entry/definition/{module}` | 页面与 API 共用的字段/必填定义（含当前规则动态必填） |
| `GET /api/entry/rules` / `GET /api/entry/rules/{version}` | 规则版本列表 / 查旧版原规则 |
| `POST /api/entry/rules` | 场地方发布新版本、更新必填区域（仅场地方写口） |
| `POST /api/entry/permits` / `GET /api/entry/permits/{accept_no}` | 签发 / 查询旧单续办许可 |
| `POST /api/transport/{id}/supplement-area` | 司机补报卸车区（别名 `/api/entry/transport/{id}/supplement-area`） |
| `GET /api/entry/acceptance/{accept_no}` | 受理号恢复对账（车数 / 车号 / 判定） |
| `GET /api/entry/verdict/transport/{id}` | 只读规则判定（可带 `?as_of=`） |
| `GET /api/entry/scenario` / `GET /api/entry/clock` | 剧情总览 / 当前业务时钟 |

前端在「场地面审」页提供规则发布与续办许可面板，在「婚车调度」页提供只读规则卡、
受理号恢复查询（打开即查剧情受理号）、行内「进场判定」「补报卸车区」与判定拦截面板；
其余 16 个模块仍走原表单、原动作与原回执，行为不变。

端到端剧情核验脚本（仅标准库，需先启动后端）：

```bash
cd backend && .venv/bin/uvicorn app.main:app --port 8000 &
python3 /workspace/verify/e2e_scenario.py http://127.0.0.1:8000
python3 /workspace/verify/regress_modules.py   # 18 模块服务层回归（自动临时库）
```
