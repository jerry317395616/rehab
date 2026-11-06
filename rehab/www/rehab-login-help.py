"""Public authentication guidance. Does not accept identity or expose account data."""
no_cache = 1


def get_context(context):
    context.no_cache = 1
    context.title = '医院账号登录与认证帮助'

