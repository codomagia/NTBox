"""Resolve opt-in ACL targets without allowing aliases or traversal."""

def access_paths(config, root, state):
    from ntbox.bundle import fields, local

    access = config.get('state_access', {})
    fields(access, (), ('full_control',))
    targets = access.get('full_control', [])
    if not isinstance(targets, list) or len(targets) > 32:
        raise ValueError('state_access.full_control must contain at most 32 folders')
    if targets and config['application']['mode'] != 'portable':
        raise ValueError('state_access is available only in portable mode')

    paths = []
    seen = set()
    for path in targets:
        if not isinstance(path, str) or any(
            not part or part.endswith((' ', '.')) or
            any(ord(c) < 32 or c in '\\:*?"<>|' for c in part)
            for part in path.split('/')
        ):
            raise ValueError('State access paths must be relative folders with slash separators')
        target = state.joinpath(*path.split('/'))
        relative = target.relative_to(root).as_posix()
        if local(root, relative) != target or (target.exists() and not target.is_dir()):
            raise ValueError('State access target must be an ordinary directory inside state')
        if len(relative.encode('utf-16-le')) >= 2048 or relative.casefold() in seen:
            raise ValueError('State access path is too long or duplicated')
        seen.add(relative.casefold())
        paths.append(relative)
    return paths
