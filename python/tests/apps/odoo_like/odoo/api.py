def call_kw(model, name, args, kwargs):
    return getattr(model, name)(*args, **kwargs)
