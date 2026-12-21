"""Schemas for registration, login, refresh rotation, RBAC staff, and PIN switching."""

from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class UserSummary(BaseModel):
    id: UUID
    full_name: str
    email: str | None
    phone: str | None


class StoreMembershipSummary(BaseModel):
    store_id: UUID
    store_name: str
    registration_type: str
    role: str
    layout: str | None = None


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    device_name: str = Field(default="Web Browser", max_length=120)

    @model_validator(mode="after")
    def _require_email_or_phone(self) -> "RegisterRequest":
        if not (self.email and self.email.strip()) and not (self.phone and self.phone.strip()):
            raise ValueError("Provide either an email address or a phone number.")
        if self.email is not None:
            self.email = self.email.strip().lower() or None
        if self.phone is not None:
            self.phone = self.phone.strip() or None
        return self


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)
    store_id: UUID | None = None
    device_code: str | None = Field(default=None, max_length=16)
    device_name: str = Field(default="Web Terminal", max_length=120)


class SelectStoreRequest(BaseModel):
    store_id: UUID
    device_code: str | None = Field(default="D1", max_length=16)


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserSummary
    active_store_id: UUID | None = None
    active_role: str | None = None
    active_device_id: UUID | None = None
    stores: list[StoreMembershipSummary] = []


class CreateStaffRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(pattern="^(owner|manager|cashier|captain|kitchen_chef|inventory_clerk)$")
    pin: str | None = Field(default=None, pattern=r"^\d{4}$")

    @model_validator(mode="after")
    def _require_contact(self) -> "CreateStaffRequest":
        if not (self.email and self.email.strip()) and not (self.phone and self.phone.strip()):
            raise ValueError("Staff member requires email or phone.")
        if self.email is not None:
            self.email = self.email.strip().lower() or None
        if self.phone is not None:
            self.phone = self.phone.strip() or None
        return self


class SetStaffPinRequest(BaseModel):
    membership_id: UUID
    pin: str = Field(pattern=r"^\d{4}$")


class PinSwitchRequest(BaseModel):
    membership_id: UUID
    pin: str = Field(pattern=r"^\d{4}$")
    device_id: UUID | None = None


class StaffMemberResponse(BaseModel):
    membership_id: UUID
    user_id: UUID
    full_name: str
    email: str | None
    phone: str | None
    role: str
    has_pin: bool
    is_locked: bool
    is_active: bool


class UpdateStaffRequest(BaseModel):
    role: str | None = Field(
        default=None,
        pattern="^(owner|manager|cashier|captain|kitchen_chef|inventory_clerk)$",
    )
    is_active: bool | None = None
    pin: str | None = Field(default=None, pattern=r"^\d{4}$")
    unlock_pin: bool = False


class PinStaffOption(BaseModel):
    membership_id: UUID
    user_id: UUID
    full_name: str
    role: str
    has_pin: bool
    is_locked: bool


class PinContextResponse(BaseModel):
    current_user_id: UUID
    current_user_name: str
    current_role: str
    device_id: UUID | None
    staff: list[PinStaffOption]
