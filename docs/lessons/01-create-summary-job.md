# 第 1 课 · 为一条 Item 创建摘要任务

[课程大纲](../../COURSE.md) · 后端 · 代码基准 `74260e4`

在 Items 页面建一条「报销期限」，正文写「出差结束后 10 个工作日内提交报销申请」。用户点一次生成，服务器就为这条笔记创建一条任务，返回可供后续查询的任务 ID。先在 Swagger 把这条链路跑通。

## 1. 画出数据关系

```text
User ──1:N──> Item ──1:N──> SummaryJob ──1:N──> SummaryEvent
              笔记            一次生成任务            任务中的一次变化
```

假设同一篇笔记生成了两次摘要。两条任务具有相同的 `item_id` 和各自的 `id`。第一次生成到 60% 时，详情页读 `summary_job.progress` 就能显示当前进度。要回放「开始、30%、60%」的过程，则按该任务的 `seq` 读取 `summary_event`。第 8 课才开始写事件，本课创建任务后事件表为空是正常结果。

| 项目类型 | 对照 Java | 要观察的内容 |
| --- | --- | --- |
| `SummaryJob` | JPA Entity | 数据库映射、外键、状态和时间 |
| `SummaryEvent` | 子表实体 | 同一任务内 `(job_id, seq)` 唯一，另一任务可以从 1 重新计数 |
| `SummaryJobPublic` | 响应 DTO | 只公开标量字段，序列化时避开双向关联 |
| `SessionDep`、`CurrentUser` | 请求级 EntityManager、当前用户参数解析器 | FastAPI 在调用路由前解析依赖 |

## 2. 手写模型，核对迁移

1. 在 [models.py](../../backend/app/models.py) 找到 `Item`。用 `item_id` 表示数据库外键，用 `back_populates` 配对 `Item.summary_jobs` 和 `SummaryJob.item`。再给任务配一组 `events`。项目使用 Python 3.14，按文件现有的关联写法定义类型。
2. 给任务设置 `pending`、`0` 和可空的结果、错误。`default_factory=uuid.uuid4` 会为每个实例调用一次工厂。两个时间字段也在实例化时赋初值，后续更新进度时要维护 `updated_at`。
3. 查看 [配置](../../backend/app/core/config.py)、[连接引擎](../../backend/app/core/db.py) 和 [迁移入口](../../backend/app/alembic/env.py)。从 `backend` 运行时，三者使用根目录 `.env` 对应的 `DATABASE_URL`。本地按项目默认配置连接 PostgreSQL，主机 `localhost`，端口 `5432`，数据库 `app`，用户 `postgres`，密码取本地配置，展开 `public → Tables`。Docker 网络内的主机名为 `db`。
4. 从项目根目录启动依赖，进入后端目录核对迁移版本。首次搭建环境可按 [Windows 启动说明](../../development.md) 安装依赖和初始化用户。

```powershell
docker compose up -d db mailpit
Set-Location backend
uv run alembic current
uv run alembic heads
uv run alembic upgrade head
```

仓库已经包含 [迁移 07b95f0ff38b](../../backend/app/alembic/versions/07b95f0ff38b_add_summary_job_and_summary_event_tables.py)。只有从第 1 课之前的版本重做、且数据库已迁移到旧版 head 时，才在写完模型后执行 `uv run alembic revision --autogenerate -m "add summary_job and summary_event tables"`，检查生成的内容，再执行升级。检查重点是外键、唯一约束和索引。迁移里的 `progress` 是整数列，`ge/le` 没有生成数据库 `CHECK` 约束。

在数据库客户端运行以下查询。如果表名返回空值，先核对当前库和迁移版本，再刷新表列表。

```sql
SELECT current_database(), current_schema(), current_user;
SELECT version_num FROM public.alembic_version;
SELECT to_regclass('public.summary_job'), to_regclass('public.summary_event');
```

## 3. 写 POST 并单步跟踪事务

在 [items.py](../../backend/app/api/routes/items.py) 找到 `router` 的 `/items` 前缀。[应用入口](../../backend/app/main.py) 已经加上 `/api/v1`。新增的装饰器只需声明 `/{item_id}/summary-jobs`。调用方提供路径上的 Item UUID 和登录身份，服务端决定任务的初始状态。

从 `backend` 启动开发服务，打开 [Swagger](http://localhost:8000/docs)，点 **Authorize** 登录。用 `GET /api/v1/items/` 取得自己记录的 `id`，在创建接口点 **Try it out**，填入 `item_id` 后执行。要断点调试时，在 IDE 以 Debug 模式启动同一后端实例。

```powershell
$env:PYTHONUTF8 = "1"
uv run fastapi dev
```

| 断点或单步位置 | 在调试器里看什么 |
| --- | --- |
| `session.get(Item, item_id)` | `item_id` 已转成 UUID，比较 `item.owner_id` 和 `current_user.id` |
| 执行 `SummaryJob(...)` 后 | 已有任务 UUID，业务状态为 `pending`，此时数据库尚无该行 |
| 执行 `session.add(...)` 后 | `session.new` 中有对象。对照 Hibernate 的 persist，等待 flush |
| 执行 `session.commit()` 后 | flush 发出 INSERT，事务提交。另一个连接开启新查询即可看到该行 |
| `session.refresh(...)` 和返回处 | 按主键重新读取，再用 `model_validate` 构造 DTO |

业务状态 `pending` 和 ORM 的待插入状态属于两个维度。提交后实体已持久化，业务上仍在等第 6 课的执行逻辑。

## 4. 验收

- [ ] 合法请求返回 **201**。记录响应中的 `id`，确认 `item_id` 等于路径参数、`status` 为 `pending`、`progress` 为 0，`result` 和 `error` 都为 null。
- [ ] 同一个 Item 再创建一次，得到另一个任务 ID。保留这两个 ID，下一课用它们做查询。
- [ ] 已登录时，非法 UUID 返回 422，合法但不存在的 Item UUID 返回 404，普通用户用别人的 Item UUID 返回 403。比较失败请求前后的记录数。

```sql
SELECT id, item_id, status, progress, result, error, created_at, updated_at
FROM public.summary_job
ORDER BY created_at DESC
LIMIT 10;
```

## 5. 本课最终代码

按文件合并以下代码。`models.py` 展示本课涉及的导入、时间函数和完整实体定义，文件中已有的用户、Item 基类和其他 DTO 继续使用。第 2 课会把路由里的权限判断抽出来。

### models.py · 导入与时间函数

```python
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import EmailStr
from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel


def get_datetime_utc() -> datetime:
    return datetime.now(UTC)
```

### models.py · Item 与摘要模型

```python
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")
    summary_jobs: list[SummaryJob] = Relationship(
        back_populates="item", cascade_delete=True
    )


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


class SummaryJob(SQLModel, table=True):
    __tablename__ = "summary_job"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    item_id: uuid.UUID = Field(
        foreign_key="item.id", nullable=False, ondelete="CASCADE", index=True
    )
    status: str = Field(default="pending", max_length=20, index=True)
    progress: int = Field(default=0, ge=0, le=100)
    result: str | None = Field(default=None)
    error: str | None = Field(default=None)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    updated_at: datetime | None = Field(default_factory=get_datetime_utc)

    item: Item | None = Relationship(back_populates="summary_jobs")
    events: list[SummaryEvent] = Relationship(back_populates="job", cascade_delete=True)


class SummaryEvent(SQLModel, table=True):
    __tablename__ = "summary_event"
    __table_args__ = (
        UniqueConstraint("job_id", "seq", name="uq_summary_event_job_seq"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    job_id: uuid.UUID = Field(
        foreign_key="summary_job.id", nullable=False, ondelete="CASCADE", index=True
    )
    seq: int = Field(ge=1)
    event: str = Field(max_length=50)
    data: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime | None = Field(default_factory=get_datetime_utc)

    job: SummaryJob | None = Relationship(back_populates="events")


class SummaryJobPublic(SQLModel):
    id: uuid.UUID
    item_id: uuid.UUID
    status: str
    progress: int
    result: str | None = None
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
```

### items.py · 导入、路由前缀和新增方法

```python
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep
from app.models import (
    Item,
    ItemCreate,
    ItemPublic,
    ItemsPublic,
    ItemUpdate,
    Message,
    SummaryJob,
    SummaryJobPublic,
)

router = APIRouter(prefix="/items", tags=["items"])


@router.post(
    "/{item_id}/summary-jobs", status_code=201, response_model=SummaryJobPublic
)
def create_summary_job(
    session: SessionDep, current_user: CurrentUser, item_id: uuid.UUID
) -> SummaryJobPublic:
    item = session.get(Item, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    if not current_user.is_superuser and (item.owner_id != current_user.id):
        raise HTTPException(status_code=403, detail="Not enough permissions")
    summary_job = SummaryJob(item_id=item.id)

    session.add(summary_job)
    session.commit()
    session.refresh(summary_job)

    return SummaryJobPublic.model_validate(summary_job)
```

<details>
<summary>展开完整 Alembic 迁移，核对建表顺序和回滚顺序</summary>

```python
"""add summary_job and summary_event tables

Revision ID: 07b95f0ff38b
Revises: fe56fa70289e
Create Date: 2026-12-24 14:58:53.540219

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel.sql.sqltypes


# revision identifiers, used by Alembic.
revision = '07b95f0ff38b'
down_revision = 'fe56fa70289e'
branch_labels = None
depends_on = None


def upgrade():
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table('summary_job',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('item_id', sa.Uuid(), nullable=False),
    sa.Column('status', sqlmodel.sql.sqltypes.AutoString(length=20), nullable=False),
    sa.Column('progress', sa.Integer(), nullable=False),
    sa.Column('result', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('error', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('created_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
    sa.Column('updated_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
    sa.ForeignKeyConstraint(['item_id'], ['item.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_summary_job_item_id'), 'summary_job', ['item_id'], unique=False)
    op.create_index(op.f('ix_summary_job_status'), 'summary_job', ['status'], unique=False)
    op.create_table('summary_event',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('job_id', sa.Uuid(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('event', sqlmodel.sql.sqltypes.AutoString(length=50), nullable=False),
    sa.Column('data', sa.JSON(), nullable=False),
    sa.Column('created_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
    sa.ForeignKeyConstraint(['job_id'], ['summary_job.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('job_id', 'seq', name='uq_summary_event_job_seq')
    )
    op.create_index(op.f('ix_summary_event_job_id'), 'summary_event', ['job_id'], unique=False)
    # ### end Alembic commands ###


def downgrade():
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index(op.f('ix_summary_event_job_id'), table_name='summary_event')
    op.drop_table('summary_event')
    op.drop_index(op.f('ix_summary_job_status'), table_name='summary_job')
    op.drop_index(op.f('ix_summary_job_item_id'), table_name='summary_job')
    op.drop_table('summary_job')
    # ### end Alembic commands ###
```

</details>

---

[课程大纲](../../COURSE.md)　·　[下一课 · 第 2 课](02-read-summary-job.md)
