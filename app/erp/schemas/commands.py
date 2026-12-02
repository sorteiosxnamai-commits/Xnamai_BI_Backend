"""Entradas (comandos) da API ERP. Dinheiro e quantidades entram como Decimal."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

DOCUMENT_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789./- ")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CustomerFields(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    tradeName: str | None = Field(default=None, max_length=300)
    personType: Literal["F", "J"] | None = None
    document: str | None = Field(default=None, min_length=3, max_length=40)
    stateRegistration: str | None = Field(default=None, max_length=40)
    street: str | None = Field(default=None, max_length=300)
    number: str | None = Field(default=None, max_length=40)
    complement: str | None = Field(default=None, max_length=200)
    district: str | None = Field(default=None, max_length=200)
    zipCode: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=5)
    email: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=60)
    mobile: str | None = Field(default=None, max_length=60)
    segmentId: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("document")
    @classmethod
    def document_charset(cls, value: str | None) -> str | None:
        # Documentos alfanuméricos são válidos: não se removem letras.
        if value is not None and not set(value) <= DOCUMENT_CHARS:
            raise ValueError("Documento contém caracteres inválidos")
        return value.strip() if value else value


def _http_link(value: str | None) -> str | None:
    if value is None:
        return None
    if not value.startswith(("http://", "https://")):
        raise ValueError("Use um link http ou https")
    return value


class ProductVariantInput(Strict):
    code: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=400)
    externalStock: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)

    @field_validator("code", "name")
    @classmethod
    def strip_variant(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class ProductFields(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=400)
    code: str | None = Field(default=None, max_length=100)
    unit: str | None = Field(default=None, max_length=30)
    categoryId: str | None = Field(default=None, max_length=200)
    listPrice: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    minimumPrice: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    externalStock: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    ncm: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=4000)
    description: str | None = Field(default=None, max_length=8000)
    imageUrl: str | None = Field(default=None, max_length=1000)
    photos: list[str] | None = Field(default=None, max_length=12)
    videos: list[str] | None = Field(default=None, max_length=8)
    active: bool | None = None
    onMercos: bool | None = None
    grossWeight: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    width: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    height: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    length: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    supplierCode: str | None = Field(default=None, max_length=80)
    barcode: str | None = Field(default=None, max_length=80)
    lot: str | None = Field(default=None, max_length=80)
    receivedAt: date | None = None
    packKind: Literal["unit", "box"] | None = None
    cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    stockLocation: str | None = Field(default=None, max_length=200)
    variants: list[ProductVariantInput] | None = Field(default=None, max_length=40)

    @field_validator(
        "name", "code", "unit", "categoryId", "ncm", "notes", "description", "imageUrl",
        "supplierCode", "barcode", "lot", "stockLocation",
    )
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("imageUrl")
    @classmethod
    def image_link(cls, value: str | None) -> str | None:
        return _http_link(value)

    @field_validator("photos", "videos")
    @classmethod
    def media_links(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned = []
        for item in values:
            text = item.strip()
            if text:
                cleaned.append(_http_link(text))
        return cleaned


class ProductCreate(ProductFields):
    name: str = Field(min_length=1, max_length=400)
    listPrice: Decimal = Field(ge=0, max_digits=18, decimal_places=2)


class ProductPatch(ProductFields):
    expectedVersion: int = Field(ge=1)


class ReceiptLine(Strict):
    """Uma linha da planilha genérica de recebimento."""

    productId: str | None = Field(default=None, max_length=200)
    supplierId: str | None = Field(default=None, max_length=80)
    supplierName: str | None = Field(default=None, max_length=300)
    orderNumber: str | None = Field(default=None, max_length=80)
    receivedAt: date | None = None
    lot: str | None = Field(default=None, max_length=80)
    code: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=400)
    variation: str | None = Field(default=None, max_length=400)
    quantity: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    unitPrice: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    unit: str | None = Field(default=None, max_length=30)
    stockLocation: str | None = Field(default=None, max_length=200)
    grossWeight: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    height: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    length: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    width: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    ncm: str | None = Field(default=None, max_length=20)
    imageUrl: str | None = Field(default=None, max_length=1000)
    onMercos: bool | None = None

    @field_validator(
        "productId", "supplierId", "supplierName", "orderNumber", "lot", "code",
        "description", "variation", "unit", "stockLocation", "ncm", "imageUrl",
    )
    @classmethod
    def strip_receipt(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("imageUrl")
    @classmethod
    def receipt_image(cls, value: str | None) -> str | None:
        return _http_link(value)


class ReceiptBatch(Strict):
    lines: list[ReceiptLine] = Field(min_length=1, max_length=200)


class CategoryWrite(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    parentId: str | None = Field(default=None, max_length=200)
    active: bool | None = None

    @field_validator("name", "parentId")
    @classmethod
    def strip_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class CategoryCreate(CategoryWrite):
    name: str = Field(min_length=1, max_length=300)


class CategoryPatch(CategoryWrite):
    expectedVersion: int = Field(ge=1)


class CustomerCreate(CustomerFields):
    name: str = Field(min_length=1, max_length=300)


class CustomerPatch(CustomerFields):
    expectedVersion: int = Field(ge=1)


class OrderItemInput(Strict):
    productId: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unitPrice: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    discount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)


class OrderCreate(Strict):
    customerId: str = Field(min_length=1, max_length=200)
    items: list[OrderItemInput] = Field(min_length=1, max_length=500)
    paymentConditionId: str | None = None
    priceTableId: str | None = None
    carrierId: str | None = None
    orderTypeId: str | None = None
    sellerId: str | None = None
    notes: str | None = Field(default=None, max_length=4000)


class OrderPatch(Strict):
    expectedVersion: int = Field(ge=1)
    notes: str | None = Field(default=None, max_length=4000)
    paymentConditionId: str | None = None
    carrierId: str | None = None
    expectedDeliveryDate: date | None = None
    items: list[OrderItemInput] | None = Field(default=None, min_length=1, max_length=500)


class OrderCancelInput(Strict):
    expectedVersion: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=1000)


class OrderBillingInput(Strict):
    """Registro de faturamento no Mercos. NÃO é emissão fiscal."""

    expectedVersion: int = Field(ge=1)
    billedValue: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    billedAt: date
    invoiceNumber: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=5000)


class ReconcileInput(Strict):
    decision: Literal["check", "confirm_created", "confirm_not_created"]
    externalId: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)


class ConflictResolveInput(Strict):
    resolution: Literal["use_local", "use_external"]
    note: str | None = Field(default=None, max_length=1000)


class SyncRequest(Strict):
    resource: str = "all"
    full: bool = False


class TitleInput(Strict):
    customerId: str
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    dueDate: date
    orderId: str | None = None


class OperatorInput(Strict):
    username: str = Field(min_length=1, max_length=200)
    displayName: str | None = Field(default=None, max_length=200)
    roles: list[str] = Field(default_factory=list)
    active: bool = True


class SupplierInput(Strict):
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=300)
    document: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=60)
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=5)
    paymentTerms: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=4000)


class PurchaseItemInput(Strict):
    productId: str | None = Field(default=None, max_length=200)
    description: str = Field(min_length=1, max_length=400)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unitCost: Decimal = Field(ge=0, max_digits=18, decimal_places=4)


class PurchaseOrderInput(Strict):
    supplierId: int
    expectedDate: date | None = None
    notes: str | None = Field(default=None, max_length=4000)
    items: list[PurchaseItemInput] = Field(min_length=1, max_length=500)


class PurchaseCancelInput(Strict):
    reason: str = Field(min_length=3, max_length=1000)


class ReceiptLine(Strict):
    itemId: int
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class PayableInput(Strict):
    dueDate: date
    installments: int = Field(default=1, ge=1, le=60)
    categoryId: int | None = None
    costCenterId: int | None = None


class ReceiptInput(Strict):
    warehouseId: int
    invoiceNumber: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[ReceiptLine] = Field(min_length=1)
    payable: PayableInput | None = None


class WarehouseInput(Strict):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)


class AdjustmentInput(Strict):
    warehouseId: int
    productId: str = Field(min_length=1, max_length=200)
    newQuantity: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    reason: str = Field(min_length=3, max_length=1000)


class TransferInput(Strict):
    fromWarehouseId: int
    toWarehouseId: int
    productId: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    reason: str | None = Field(default=None, max_length=1000)


class ReservationInput(Strict):
    warehouseId: int
    productId: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    orderId: str | None = None


class AuthorityInput(Strict):
    authority: Literal["mercos", "erp"]
    scope: str = ""
    reason: str = Field(min_length=3, max_length=1000)
    cutoverReconciled: bool = False


class FinAccountInput(Strict):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["cash", "bank"] = "bank"
    openingBalance: Decimal = Field(default=Decimal("0"), max_digits=18, decimal_places=2)


class FinCategoryInput(Strict):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["income", "expense"] = "expense"


class CostCenterInput(Strict):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)


class FinTitleInput(Strict):
    kind: Literal["payable", "receivable"]
    description: str = Field(min_length=1, max_length=400)
    total: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    firstDueDate: date
    installments: int = Field(default=1, ge=1, le=60)
    supplierId: int | None = None
    customerId: str | None = None
    categoryId: int | None = None
    costCenterId: int | None = None
    number: str | None = Field(default=None, max_length=60)


class SettlementInput(Strict):
    accountId: int
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    reference: str | None = Field(default=None, max_length=120)


class ReversalInput(Strict):
    reason: str = Field(min_length=3, max_length=1000)


class LoginInput(Strict):
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordInput(Strict):
    currentPassword: str = Field(min_length=1, max_length=200)
    newPassword: str = Field(min_length=1, max_length=200)


class SetPasswordInput(Strict):
    """Sem `temporaryPassword`, o servidor gera uma senha temporária."""

    temporaryPassword: str | None = Field(default=None, max_length=200)


class AttendanceEstimates(Strict):
    boxes: int | None = Field(ge=1, le=100000)
    minutes: int | None = Field(ge=1, le=100000)


class DeliveryProofInput(Strict):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    capturedAt: AwareDatetime
    fileBase64: str = Field(min_length=4, max_length=6990508)


class AttendanceCreate(Strict):
    customerCode: str | None = Field(default=None, max_length=80)
    customerId: str | None = Field(default=None, max_length=200)
    digisacProtocol: str | None = Field(default=None, max_length=40)
    orderNumbers: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("customerCode", "customerId", "digisacProtocol")
    @classmethod
    def strip_attendance(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("orderNumbers")
    @classmethod
    def clean_orders(cls, values: list[str]) -> list[str]:
        cleaned = []
        for item in values:
            text = item.strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned


class AttendanceOrderInput(Strict):
    orderNumber: str = Field(min_length=1, max_length=100)

    @field_validator("orderNumber")
    @classmethod
    def strip_order(cls, value: str) -> str:
        return value.strip()


class PickLineInput(Strict):
    orderId: str = Field(min_length=1, max_length=200)
    position: int = Field(ge=0)
    location: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    shortageNote: str | None = Field(default=None, max_length=500)
    confirmShortage: bool = False

    @field_validator("location", "shortageNote")
    @classmethod
    def strip_pick(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class StageMarkInput(Strict):
    stage: Literal["nf", "sep", "conf", "prep", "ship", "delivered"]
    mark: Literal["pending", "ok", "error"]


class KanbanColumnInput(Strict):
    column: Literal["open", "picking", "conferring", "prep", "ship", "delivered"]
