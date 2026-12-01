from pydantic import BaseModel, Field

class PunchRequest(BaseModel):
    employee_id: int = Field(gt=0)
    punch_type: str = Field(pattern="^(in|out)$")

class EmployeeRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    department: str = ""
    qr_token: str = ""
