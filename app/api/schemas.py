from pydantic import BaseModel, Field


class Backup(BaseModel):
    id: str
    date: str
    products: int
    sales: int
    customers: int


class BackupList(BaseModel):
    folder: str
    failed: bool = Field(description="Whether the last attempt to make one failed.")
    backups: list[Backup] = Field(description="From newest to oldest.")


class Created(BaseModel):
    created: bool = Field(description="False when nothing changed since the last backup.")


class RestoreRequest(BaseModel):
    id: str = Field(max_length=64)


class Restored(BaseModel):
    revision: int


class ErrorMessage(BaseModel):
    error: str


class Health(BaseModel):
    status: str
