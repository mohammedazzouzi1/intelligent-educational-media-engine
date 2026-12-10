"""Assign motion modes, camera moves, and transitions across a scene plan."""

FULL, CINE, STILL = 'FULL', 'CINEMATIC', 'STILL'
MODE_NAMES = {FULL: 'FULL MOTION', CINE: 'CINEMATIC MOTION', STILL: 'CINEMATIC STILL'}
TARGET = {FULL: 0.60, CINE: 0.30, STILL: 0.10}
TOLERANCE = 0.20
CAMERAS = {FULL: ['tracking', 'slow push-in', 'handheld drift', 'low-angle track', 'crane down'],
           CINE: ['dolly in', 'crane up', 'orbit', 'lateral truck', 'dolly out'],
           STILL: ['locked-off', 'very slow push']}
DARK = {'darkness'}


def direct(plan):
    scenes = plan['scenes']
    violations, warnings = [], []
    prev_cam = None
    for i, sc in enumerate(scenes):
        if sc.get('must_animate') and sc['mode'] == STILL:
            sc['mode'] = FULL
            warnings.append(f"{sc['scene_id']}: important action was STILL -> forced FULL")
        if sc['duration'] > 6 and sc['mode'] == STILL:
            sc['mode'] = CINE
            warnings.append(f"{sc['scene_id']}: still longer than 6 s -> CINEMATIC")
        pool = CAMERAS[sc['mode']]
        if sc.get('camera_fixed') and sc.get('camera_movement'):  # directed by a human storyboard: keep it
            cam = sc['camera_movement']
            if cam == prev_cam:
                warnings.append(f"{sc['scene_id']}: same camera move as the previous scene ({cam})")
        else:
            cam = next((c for c in (pool[i % len(pool):] + pool[:i % len(pool)]) if c != prev_cam), pool[0])
        sc['camera_movement'], prev_cam = cam, cam
        sc['animation_type'] = MODE_NAMES[sc['mode']]
        nxt = scenes[i + 1] if i + 1 < len(scenes) else None
        if nxt is None:
            sc['transition'] = 'fade_out'
        elif sc.get('state') and nxt.get('state') and sc['state'].split('_')[0] != nxt['state'].split('_')[0] \
                and 'anim' not in nxt['state'] and 'storm' not in nxt['state']:
            sc['transition'] = 'dip_black'
        elif sc.get('state') and sc.get('location') != nxt.get('location'):
            sc['transition'] = 'crossfade'
        elif sc.get('state'):
            sc['transition'] = 'cut'
        elif sc.get('event') in DARK or nxt.get('event') in DARK:
            sc['transition'] = 'dip_black' if (sc.get('event') in DARK) != (nxt.get('event') in DARK) else 'cut'
        elif nxt.get('recipe') == sc.get('recipe'):
            sc['transition'] = 'cut'
        else:
            sc['transition'] = 'crossfade'
        if sc.get('needs_direction'):
            (violations if sc.get('line_kind') == 'fact' else warnings).append(f"{sc['scene_id']}: no visual event for «{sc['narration']}»")
        if sc.get('recipe') is None:
            warnings.append(f"{sc['scene_id']}: no renderer recipe yet ({sc.get('event')})")
    total = sum(s['duration'] for s in scenes) or 1
    share = {m: round(sum(s['duration'] for s in scenes if s['mode'] == m) / total, 3) for m in TARGET}
    full_like = share[FULL]
    for m, t in TARGET.items():
        if abs(share[m] - t) > TOLERANCE:
            warnings.append(f'{MODE_NAMES[m]} share {share[m]:.0%} vs target {t:.0%}')
    if share[STILL] > 0.5:
        violations.append('more than half of the film is still images: rejected')
    for a, b in zip(scenes, scenes[1:]):
        if a.get('recipe') == b.get('recipe') and a.get('params') == b.get('params') and a['camera_movement'] == b['camera_movement']:
            warnings.append(f"{a['scene_id']}/{b['scene_id']}: identical consecutive shots")
    plan['director_report'] = {'shares': {MODE_NAMES[m]: v for m, v in share.items()}, 'full_motion_share': full_like,
                               'scenes': len(scenes), 'violations': violations, 'warnings': warnings,
                               'ok': not violations}
    return plan
