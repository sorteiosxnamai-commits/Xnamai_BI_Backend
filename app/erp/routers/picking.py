"""Quadro de status do pedido e separação."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.erp.auth import ErpUser, erp_user, require
from app.erp.common import http_error
from app.erp.config import erp_settings
from app.erp.db import erp_db
from app.erp.schemas.commands import (
    AttendanceCreate,
    AttendanceOrderInput,
    KanbanColumnInput,
    PickLineInput,
    StageMarkInput,
)
from app.erp.services import picking

router = APIRouter(tags=["erp-picking"])


def cid() -> str:
    return erp_settings().erp_connection_id


def can_pick(user: ErpUser = Depends(erp_user)) -> ErpUser:
    if user.can("inventory:adjust") or user.can("orders:write"):
        return user
    raise http_error(403, "forbidden", "Sem permissão para separar pedidos", permission="inventory:adjust")


@router.get("/attendances", summary="Quadro de status dos atendimentos")
def list_attendances(
    q: str | None = None,
    status: str | None = Query(default=None, pattern="^(open|picking|conferring|done)$"),
    user: ErpUser = Depends(require("read")),
    db: Session = Depends(erp_db),
):
    return picking.list_board(db, cid(), q, status)


@router.post("/attendances", status_code=201, summary="Abre um atendimento com protocolo")
def create_attendance(
    body: AttendanceCreate,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    result = picking.create_attendance(db, user, cid(), body)
    db.commit()
    return result


@router.get("/attendances/{protocol}", summary="Atendimento, separação e resumo")
def get_attendance(
    protocol: str,
    user: ErpUser = Depends(require("read")),
    db: Session = Depends(erp_db),
):
    return picking.get_attendance(db, cid(), protocol)


@router.post("/attendances/{protocol}/orders", summary="Acrescenta um pedido ao atendimento")
def add_attendance_order(
    protocol: str,
    body: AttendanceOrderInput,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    result = picking.add_order(db, user, cid(), protocol, body.orderNumber)
    db.commit()
    return result


@router.post("/attendances/{protocol}/picking/start", summary="Inicia a separação e o tempo")
def start_picking(
    protocol: str,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    result = picking.start_picking(db, user, cid(), protocol)
    db.commit()
    return result


@router.post("/attendances/{protocol}/picking/finish", summary="Encerra a separação e pausa o tempo")
def finish_picking(
    protocol: str,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    result = picking.finish_picking(db, user, cid(), protocol)
    db.commit()
    return result


@router.post("/attendances/{protocol}/picking/lines", summary="Lê o local e lança a quantidade")
def scan_line(
    protocol: str,
    body: PickLineInput,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    result = picking.scan_line(db, user, cid(), protocol, body)
    db.commit()
    return result


@router.post("/attendances/{protocol}/column", summary="Move o atendimento para uma coluna do kanban")
def place_column(
    protocol: str,
    body: KanbanColumnInput,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    result = picking.place_column(db, user, cid(), protocol, body)
    db.commit()
    return result


@router.post("/attendances/{protocol}/stages", summary="Marca uma etapa do quadro")
def set_stage(
    protocol: str,
    body: StageMarkInput,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    result = picking.set_mark(db, user, cid(), protocol, body)
    db.commit()
    return result
