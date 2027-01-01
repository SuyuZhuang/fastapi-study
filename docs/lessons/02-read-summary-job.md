# 第 2 课 · 按任务 ID 查询详情，复用资源权限

[第 1 课](01-create-summary-job.md) · 后端 · 代码基准 `d101e00`

拿出上节课创建的两个任务 ID。用第一个 ID 调用 `GET /api/v1/summary-jobs/{job_id}`，只拿到这一次生成的记录。登录用户能查看的范围由任务所属 Item 的所有者决定，超级管理员可以跨用户查询。

## 1. 从一次越权请求倒推依赖

普通用户 B 拿到了用户 A 的任务 ID。认证已经确认请求者是 B，接下来还需要确认 B 能否访问这个任务。数据库中的关系给出判断依据。

```text
路径 job_id → SummaryJob.item_id → Item.owner_id
                                          ↓
Bearer token → get_current_user → User.id、User.is_superuser
                                          ↓
                                 check_item_access
```

1. 读 [deps.py](../../backend/app/api/deps.py) 中的 `SessionDep` 和 `CurrentUser`。`Annotated[T, Depends(f)]` 同时表达了类型和取值方式。对照 Spring MVC，接收参数的地方类似使用自定义参数解析器，具体查询和权限逻辑在 `f` 内。
2. 将创建路由里「既非管理员又非所有者」的判断提取到 `check_item_access`。传入已经查出的 `Item` 和 `User`，让创建、更新、删除和查看摘要走同一个权限函数。每个入口负责先检查资源是否存在。
3. 写 `get_accessible_summary_job`。用 `session.get` 查任务，访问 `summary_job.item` 取得关联对象，校验后返回任务实体。像 Hibernate 的懒加载一样，第一次访问关联属性时可能发出第二条 SELECT。可以在会话仍打开时观察这个过程。
4. 定义 `AccessibleSummaryJob`。其含义是「当前用户有权访问的任务」。依赖抛出 `HTTPException` 时，路由方法不会执行。
5. 新建 [summary_jobs.py](../../backend/app/api/routes/summary_jobs.py)，声明路径 `/{job_id}`，把 `AccessibleSummaryJob` 作为参数。最后在 [API 路由汇总](../../backend/app/api/main.py) 注册。外层 [app/main.py](../../backend/app/main.py) 统一加上 `/api/v1`。

## 2. 调试依赖解析

在 [Swagger](http://localhost:8000/docs) 里授权后展开 **summary-jobs**。把 POST 响应的 `id` 填入 `job_id`。同一响应里的 `item_id` 指向笔记，把它传给这个 GET 通常会得到 404。

| 在哪里停 | 操作和预期 |
| --- | --- |
| `get_current_user` 最后一行 | 看 `user.id` 和 `user.is_superuser`。测试越权时选普通账号 |
| `get_accessible_summary_job` 开头 | 核对 `job_id` 与 POST 回包。对比两处的 `id(session)`，观察同一请求内复用的会话 |
| `item = summary_job.item` | 先看 `summary_job.item_id`，单步后核对 `item.id`。调试器提前展开关联也可能触发加载 |
| `check_item_access` | 分别用 A、B、管理员走一次条件分支 |
| `read_summary_job` | 成功才会到达，观察 ORM 对象如何转为 `SummaryJobPublic` |

**为什么路由签名里没有 `job_id`，Swagger 却有这个参数？** FastAPI 会沿 `Depends` 向下检查函数签名。`get_accessible_summary_job` 声明了 `job_id: uuid.UUID`，名称与路径模板相同，FastAPI 就能绑定、校验并生成接口描述。在 [本地 OpenAPI](http://localhost:8000/api/v1/openapi.json) 中搜索 `/api/v1/summary-jobs/{job_id}`，核对 `in=path`、`required=true`、`format=uuid`。

## 3. 验收

准备两个普通账号 A、B 和一个管理员。把 A 的任务 ID 记为 J1，A 的 Item ID 记为 I1。每次更换账号都在 Swagger 重新授权。

| 操作 | 预期 | 能验证什么 |
| --- | --- | --- |
| A 连续两次查 J1 | 200，`id=J1`、`item_id=I1`，记录数相同 | 读请求可重复 |
| B 查 J1，再为 I1 创建摘要 | 两次均为 403 | 读写使用相同的资源权限 |
| 管理员查 J1 | 200 | 管理员分支 |
| A 查一个库里不存在的合法 UUID | 404，`Summary job not found` | 查无记录 |
| A 传入 `abc` | 422 | 参数校验先于任务查询 |

如果 Swagger 没有这个接口，先检查 `include_router` 和正在运行的后端进程。若接口出现却提示缺少 query 参数，逐字比较装饰器的变量名和依赖参数名。

## 4. 本课最终代码

### backend/app/api/deps.py

完整文件包含项目原有的登录与会话依赖。重点对照新增的 `uuid`、模型导入和末尾三个定义。

```python
import uuid
from collections.abc import Generator
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlmodel import Session

from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.models import Item, SummaryJob, TokenPayload, User

reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/login/access-token"
)


def get_db() -> Generator[Session]:
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_db)]
TokenDep = Annotated[str, Depends(reusable_oauth2)]


def get_current_user(session: SessionDep, token: TokenDep) -> User:
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
        token_data = TokenPayload(**payload)
    except InvalidTokenError, ValidationError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Could not validate credentials",
        )
    user = session.get(User, token_data.sub)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_active_superuser(current_user: CurrentUser) -> User:
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403, detail="The user doesn't have enough privileges"
        )
    return current_user


def check_item_access(item: Item, current_user: User) -> None:
    if not current_user.is_superuser and (item.owner_id != current_user.id):
        raise HTTPException(status_code=403, detail="Not enough permissions")


def get_accessible_summary_job(
    session: SessionDep, current_user: CurrentUser, job_id: uuid.UUID
) -> SummaryJob:
    summary_job = session.get(SummaryJob, job_id)
    if not summary_job:
        raise HTTPException(status_code=404, detail="Summary job not found")
    item = summary_job.item
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)
    return summary_job


AccessibleSummaryJob = Annotated[SummaryJob, Depends(get_accessible_summary_job)]
```

### backend/app/api/routes/summary_jobs.py

```python
from fastapi import APIRouter

from app.api.deps import AccessibleSummaryJob
from app.models import (
    SummaryJobPublic,
)

router = APIRouter(prefix="/summary-jobs", tags=["summary-jobs"])


@router.get("/{job_id}", response_model=SummaryJobPublic)
def read_summary_job(summary_job: AccessibleSummaryJob) -> SummaryJobPublic:
    return SummaryJobPublic.model_validate(summary_job)
```

### backend/app/api/main.py

```python
from fastapi import APIRouter

from app.api.routes import items, login, private, summary_jobs, users, utils
from app.core.config import settings

api_router = APIRouter()
api_router.include_router(login.router)
api_router.include_router(users.router)
api_router.include_router(utils.router)
api_router.include_router(items.router)
api_router.include_router(summary_jobs.router)


if settings.FASTAPI_ENV == "development":
    api_router.include_router(private.router)
```

### backend/app/api/routes/items.py

将原有依赖导入替换为下方第一行，按方法名对照三个调用点。其余导入和 `router` 沿用第 1 课。

```python
from app.api.deps import CurrentUser, SessionDep, check_item_access


@router.put("/{id}", response_model=ItemPublic)
def update_item(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    id: uuid.UUID,
    item_in: ItemUpdate,
) -> ItemPublic:
    """
    Update an item.
    """
    item = session.get(Item, id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)
    update_dict = item_in.model_dump(exclude_unset=True)
    item.sqlmodel_update(update_dict)
    session.add(item)
    session.commit()
    session.refresh(item)
    return ItemPublic.model_validate(item)


@router.delete("/{id}")
def delete_item(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Message:
    """
    Delete an item.
    """
    item = session.get(Item, id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)
    session.delete(item)
    session.commit()
    return Message(message="Item deleted successfully")


@router.post(
    "/{item_id}/summary-jobs", status_code=201, response_model=SummaryJobPublic
)
def create_summary_job(
    session: SessionDep, current_user: CurrentUser, item_id: uuid.UUID
) -> SummaryJobPublic:
    item = session.get(Item, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)
    summary_job = SummaryJob(item_id=item.id)

    session.add(summary_job)
    session.commit()
    session.refresh(summary_job)

    return SummaryJobPublic.model_validate(summary_job)
```

---

[课程大纲](../../COURSE.md)　·　[上一课 · 第 1 课](01-create-summary-job.md)　·　[下一课 · 第 3 课](03-summary-dialog.md)
