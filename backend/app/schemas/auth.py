from pydantic import BaseModel, EmailStr, Field, SecretStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: str
    email: EmailStr
    full_name: str
    role: str
    password_change_required: bool = False
    model_config = {"from_attributes": True}


class SessionUserOut(UserOut):
    offline_valid_until: int
    permissions: list[str]
    accessible_modules: list[str]


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class PasswordChangeRequest(BaseModel):
    current_password: SecretStr
    new_password: SecretStr
