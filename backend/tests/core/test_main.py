from fastapi.routing import APIRoute

from app.main import custom_generate_unique_id


def _sample() -> None:
    return None


def test_generate_unique_id_uses_first_tag() -> None:
    route = APIRoute("/items/", _sample, methods=["GET"], tags=["items"])
    assert custom_generate_unique_id(route) == "items-_sample"


def test_generate_unique_id_without_tags_falls_back_to_name() -> None:
    """未打 tags 的路由没有 tags[0]：退化成只用路由名，而不是在注册阶段 IndexError。"""
    route = APIRoute("/ping/", _sample, methods=["GET"])
    assert custom_generate_unique_id(route) == "_sample"
