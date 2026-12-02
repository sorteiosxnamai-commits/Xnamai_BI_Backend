"""Quadro de status do pedido e separação."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.erp.auth import ErpUser, erp_user, require
from app.erp.common import http_error
from app.erp.config import erp_settings
from app.erp.db import erp_db
from app.erp.schemas.commands import (
    AttendanceCreate,
    AttendanceEstimates,
    AttendanceOrderInput,
    DeliveryProofInput,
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


def can_deliver(user: ErpUser = Depends(erp_user)) -> ErpUser:
    if user.can("inventory:adjust") or user.can("shipping:write"):
        return user
    raise http_error(403, "forbidden", "Sem permissão para registrar entrega", permission="shipping:write")


@router.get("/tracking/{token}", summary="Consulta pública da etapa de expedição")
def public_tracking(token: str, db: Session = Depends(erp_db)):
    if not erp_settings().erp_enabled or len(token) != 43:
        raise http_error(404, "tracking_not_found", "Acompanhamento não encontrado")
    return JSONResponse(picking.get_public_tracking(db, cid(), token), headers={"Cache-Control": "no-store"})


@router.post("/attendances/{protocol}/tracking", summary="Gera o link do cliente")
def create_tracking(
    protocol: str,
    user: ErpUser = Depends(can_pick),
    db: Session = Depends(erp_db),
):
    token = picking.create_tracking_link(db, cid(), protocol)
    db.commit()
    return JSONResponse({"token": token}, headers={"Cache-Control": "no-store"})


@router.put("/attendances/{protocol}/estimates", summary="Registra as estimativas de picking")
def set_estimates(
    protocol: str,
    body: AttendanceEstimates,
    user: ErpUser = Depends(require("inventory:adjust")),
    db: Session = Depends(erp_db),
):
    result = picking.save_estimates(db, user, cid(), protocol, body)
    db.commit()
    return result


@router.post("/attendances/{protocol}/delivery", status_code=201, summary="Registra a entrega e seu comprovante")
def record_delivery(
    protocol: str,
    body: DeliveryProofInput,
    user: ErpUser = Depends(can_deliver),
    db: Session = Depends(erp_db),
):
    result = picking.record_delivery(db, user, cid(), protocol, body)
    db.commit()
    return result


@router.get("/attendances/{protocol}/delivery/file", summary="Baixa o comprovante de entrega")
def download_delivery(
    protocol: str,
    user: ErpUser = Depends(require("read")),
    db: Session = Depends(erp_db),
):
    content, media_type = picking.get_delivery_file(db, cid(), protocol)
    extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[media_type]
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="comprovante.{extension}"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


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
