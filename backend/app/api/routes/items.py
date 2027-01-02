import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep, check_item_access
from app.models import (
    Item,
    ItemCreate,
    ItemPublic,
    ItemsPublic,
    ItemUpdate,
    Message,
    SummaryJob,
    SummaryJobListEntry,
    SummaryJobPublic,
    SummaryJobsPublic,
)
from app.summary_events import append_event
from app.summary_tasks import run_summary_job

router = APIRouter(prefix="/items", tags=["items"])


@router.get("/", response_model=ItemsPublic)
def read_items(
    session: SessionDep, current_user: CurrentUser, skip: int = 0, limit: int = 100
) -> Any:
    """
    Retrieve items.
    """

    if current_user.is_superuser:
        count_statement = select(func.count()).select_from(Item)
        count = session.exec(count_statement).one()
        statement = (
            select(Item).order_by(col(Item.created_at).desc()).offset(skip).limit(limit)
        )
        items = session.exec(statement).all()
    else:
        count_statement = (
            select(func.count())
            .select_from(Item)
            .where(Item.owner_id == current_user.id)
        )
        count = session.exec(count_statement).one()
        statement = (
            select(Item)
            .where(Item.owner_id == current_user.id)
            .order_by(col(Item.created_at).desc())
            .offset(skip)
            .limit(limit)
        )
        items = session.exec(statement).all()

    items_public = [ItemPublic.model_validate(item) for item in items]
    return ItemsPublic(data=items_public, count=count)


@router.get("/{id}", response_model=ItemPublic)
def read_item(session: SessionDep, current_user: CurrentUser, id: uuid.UUID) -> Any:
    """
    Get item by ID.
    """
    item = session.get(Item, id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    if not current_user.is_superuser and (item.owner_id != current_user.id):
        raise HTTPException(status_code=403, detail="Not enough permissions")
    return item


@router.post("/", response_model=ItemPublic)
def create_item(
    *, session: SessionDep, current_user: CurrentUser, item_in: ItemCreate
) -> Any:
    """
    Create new item.
    """
    item = Item.model_validate(item_in, update={"owner_id": current_user.id})
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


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
    session: SessionDep,
    current_user: CurrentUser,
    item_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> SummaryJobPublic:
    item = session.get(Item, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)
    summary_job = SummaryJob(item_id=item.id)

    session.add(summary_job)
    session.flush()

    append_event(session, summary_job)

    response = SummaryJobPublic.model_validate(summary_job)

    session.commit()

    background_tasks.add_task(run_summary_job, response.id)

    return response


@router.get("/{item_id}/summary-jobs", response_model=SummaryJobsPublic)
def read_summary_jobs(
    session: SessionDep,
    current_user: CurrentUser,
    item_id: uuid.UUID,
    skip: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 5,
) -> SummaryJobsPublic:
    item = session.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")

    check_item_access(item, current_user)
    belongs_to_item = SummaryJob.item_id == item_id
    count_statement = (
        select(func.count()).select_from(SummaryJob).where(belongs_to_item)
    )
    count = session.exec(count_statement).one()

    statement = (
        select(
            SummaryJob.id,
            SummaryJob.status,
            SummaryJob.progress,
            SummaryJob.created_at,
        )
        .where(belongs_to_item)
        .order_by(
            col(SummaryJob.created_at).desc().nulls_last(),
            col(SummaryJob.id).desc(),
        )
        .offset(skip)
        .limit(limit)
    )

    rows = session.exec(statement).all()

    return SummaryJobsPublic(
        data=[SummaryJobListEntry.model_validate(row) for row in rows],
        count=count,
    )
