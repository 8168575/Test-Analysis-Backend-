from fastapi import APIRouter

from app.auth import CurrentUser, UserDep

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=CurrentUser)
async def me(user: UserDep) -> CurrentUser:
    return user
