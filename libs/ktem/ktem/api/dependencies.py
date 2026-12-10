from fastapi import Depends, HTTPException, Request


def current_user(request: Request):
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="请先登录。")
    return user


def require_admin(user=Depends(current_user)):
    if not user.admin:
        raise HTTPException(status_code=403, detail="需要管理员权限。")
    return user
