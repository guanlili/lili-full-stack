import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlmodel import col, delete, func, select

from app import crud
from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_current_active_superuser,
    require_permission,
)
from app.core.audit import record_audit
from app.core.config import settings
from app.core.limiter import limiter
from app.core.security import get_password_hash, verify_password
from app.core.sessions import delete_user_refresh_tokens, revoke_user_refresh_tokens
from app.models import (
    Message,
    UpdatePassword,
    User,
    UserCreate,
    UserDeleteMe,
    UserPublic,
    UserRegister,
    UserRole,
    UsersPublic,
    UserUpdate,
    UserUpdateMe,
)
from app.utils import EmailDeliveryError, generate_new_account_email, send_email

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "/",
    dependencies=[Depends(require_permission("users.view"))],
    response_model=UsersPublic,
)
def read_users(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Any:
    """
    Retrieve users.
    """

    count_statement = select(func.count()).select_from(User)
    count = session.exec(count_statement).one()

    statement = (
        select(User)
        # id 作 tiebreaker：created_at 相同时分页稳定
        .order_by(col(User.created_at).desc(), col(User.id).desc())
        .offset(skip)
        .limit(limit)
    )
    users = session.exec(statement).all()

    users_public = [UserPublic.model_validate(user) for user in users]
    return UsersPublic(data=users_public, count=count)


@router.post(
    "/", dependencies=[Depends(get_current_active_superuser)], response_model=UserPublic
)
def create_user(
    *, session: SessionDep, user_in: UserCreate, current_user: CurrentUser
) -> Any:
    """
    Create new user.
    """
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )

    user = crud.create_user(session=session, user_create=user_in)
    record_audit(
        session=session,
        actor=current_user,
        action="user.created",
        resource_type="user",
        resource_id=user.id,
        details={"email": str(user.email)},
    )
    if settings.emails_enabled and user_in.email:
        email_data = generate_new_account_email(
            email_to=user_in.email, username=user_in.email
        )
        try:
            send_email(
                email_to=user_in.email,
                subject=email_data.subject,
                html_content=email_data.html_content,
            )
        except EmailDeliveryError:
            # 账号已经创建成功，欢迎邮件只是附带动作：不能让接口报错，
            # 否则管理员重试会得到"邮箱已存在"
            logger.exception("New account email failed to send")
    return user


@router.patch(
    "/me",
    response_model=UserPublic,
    dependencies=[Depends(require_permission("profile.view"))],
)
def update_user_me(
    *, session: SessionDep, user_in: UserUpdateMe, current_user: CurrentUser
) -> Any:
    """
    Update own user.
    """

    email_changed = bool(user_in.email) and user_in.email != current_user.email
    if user_in.email:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != current_user.id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )
    if email_changed:
        # 改绑邮箱是登录凭据变更：仅凭短命 access token 不够，必须复核当前密码
        verified, _ = verify_password(
            user_in.current_password or "", current_user.hashed_password
        )
        if not verified:
            raise HTTPException(status_code=400, detail="Incorrect password")
    user_data = user_in.model_dump(exclude_unset=True)
    user_data.pop("current_password", None)
    # 显式 {"email": null} 会绕过上面的改绑校验却仍触发 NOT NULL 违约（500），丢弃
    if user_data.get("email") is None:
        user_data.pop("email", None)
    current_user.sqlmodel_update(user_data)
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    record_audit(
        session=session,
        actor=current_user,
        action="user.self_updated",
        resource_type="user",
        resource_id=current_user.id,
        details={"fields": sorted(user_data)},
    )
    return current_user


@router.patch(
    "/me/password",
    response_model=Message,
    dependencies=[Depends(require_permission("profile.view"))],
)
def update_password_me(
    *, session: SessionDep, body: UpdatePassword, current_user: CurrentUser
) -> Any:
    """
    Update own password.
    """
    verified, _ = verify_password(body.current_password, current_user.hashed_password)
    if not verified:
        raise HTTPException(status_code=400, detail="Incorrect password")
    if body.current_password == body.new_password:
        raise HTTPException(
            status_code=400, detail="New password cannot be the same as the current one"
        )
    hashed_password = get_password_hash(body.new_password)
    current_user.hashed_password = hashed_password
    current_user.token_version += 1
    revoke_user_refresh_tokens(session=session, user_id=current_user.id)
    session.add(current_user)
    session.commit()
    record_audit(
        session=session,
        actor=current_user,
        action="user.password_changed",
        resource_type="user",
        resource_id=current_user.id,
    )
    return Message(message="Password updated successfully")


@router.get("/me", response_model=UserPublic)
def read_user_me(current_user: CurrentUser) -> Any:
    """
    Get current user.
    """
    return current_user


@router.delete(
    "/me",
    response_model=Message,
    dependencies=[Depends(require_permission("profile.view"))],
)
def delete_user_me(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    body: UserDeleteMe,
) -> Any:
    """
    Delete own user.
    """
    verified, _ = verify_password(body.current_password, current_user.hashed_password)
    if not verified:
        raise HTTPException(status_code=400, detail="Incorrect password")
    if current_user.is_superuser:
        raise HTTPException(
            status_code=403, detail="Super users are not allowed to delete themselves"
        )
    session.exec(delete(UserRole).where(col(UserRole.user_id) == current_user.id))
    delete_user_refresh_tokens(session=session, user_id=current_user.id)
    session.delete(current_user)
    session.commit()
    # 删除成功后才记审计（与 admin 删除路径一致）；AuditLog.actor_user_id 非 FK，
    # current_user 虽已从会话移除，独立事务仍可凭内存中的对象落库
    record_audit(
        session=session,
        actor=current_user,
        action="user.self_deleted",
        resource_type="user",
        resource_id=current_user.id,
    )
    return Message(message="User deleted successfully")


@router.post("/signup", response_model=UserPublic)
@limiter.limit(settings.RATE_LIMIT_SIGNUP)
def register_user(
    request: Request,  # noqa: ARG001  # slowapi 限流装饰器要求注入
    session: SessionDep,
    user_in: UserRegister,
) -> Any:
    """
    Create new user without the need to be logged in.
    """
    if not settings.USERS_OPEN_REGISTRATION:
        raise HTTPException(
            status_code=403,
            detail="Open user registration is forbidden on this server",
        )
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system",
        )
    user_create = UserCreate.model_validate(user_in)
    user = crud.create_user(session=session, user_create=user_create)
    # 与管理端建号对齐：自助注册也留痕（开放注册时的账号来源可追溯）
    record_audit(
        session=session,
        actor=user,
        action="user.signup",
        resource_type="user",
        resource_id=user.id,
        details={"email": user.email[:255]},
    )
    return user


@router.get("/{user_id}", response_model=UserPublic)
def read_user_by_id(
    user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """
    Get a specific user by id.
    """
    user = session.get(User, user_id)
    if user == current_user:
        return user
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="The user doesn't have enough privileges",
        )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.patch(
    "/{user_id}",
    dependencies=[Depends(get_current_active_superuser)],
    response_model=UserPublic,
)
def update_user(
    *,
    session: SessionDep,
    user_id: uuid.UUID,
    user_in: UserUpdate,
    current_user: CurrentUser,
) -> Any:
    """
    Update a user.
    """

    db_user = session.get(User, user_id)
    if not db_user:
        raise HTTPException(
            status_code=404,
            detail="The user with this id does not exist in the system",
        )
    if db_user.id == current_user.id and (
        user_in.is_superuser is False or user_in.is_active is False
    ):
        raise HTTPException(
            status_code=403,
            detail="Administrators cannot revoke their own admin access or deactivate themselves",
        )
    if user_in.email:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != user_id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )

    db_user = crud.update_user(session=session, db_user=db_user, user_in=user_in)
    record_audit(
        session=session,
        actor=current_user,
        action="user.updated",
        resource_type="user",
        resource_id=db_user.id,
        details={"fields": list(user_in.model_dump(exclude_unset=True))},
    )
    return db_user


@router.delete("/{user_id}", dependencies=[Depends(get_current_active_superuser)])
def delete_user(
    session: SessionDep, current_user: CurrentUser, user_id: uuid.UUID
) -> Message:
    """
    Delete a user.
    """
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user == current_user:
        raise HTTPException(
            status_code=403, detail="Super users are not allowed to delete themselves"
        )
    session.exec(delete(UserRole).where(col(UserRole.user_id) == user.id))
    delete_user_refresh_tokens(session=session, user_id=user.id)
    session.delete(user)
    session.commit()
    record_audit(
        session=session,
        actor=current_user,
        action="user.deleted",
        resource_type="user",
        resource_id=user_id,
    )
    return Message(message="User deleted successfully")
