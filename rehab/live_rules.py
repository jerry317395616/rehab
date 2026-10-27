"""Self-hosted live courses: explicit publication scope and generated HLS only."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
import json
import math
import re
from rehab.patient_portal_rules import canonical, digest, text, page

COURSE = 'Rehab Live Course'
GRANT = 'Rehab Live Grant'
SEGMENT = 'Rehab Live Segment'
EVENT = 'Rehab Live Event'
DOCTYPES = (COURSE, GRANT, SEGMENT, EVENT)
OPERATION = ContextVar('rehab_live_operation', default=None)
MAX_SEGMENTS = 7200
MAX_BYTES = 25 * 1024**3
SEGMENT_BYTES = 10 * 1024**2
TARGET_DURATION = 10
WINDOW = 8
MAX_WINDOW = 600


def live_window(rows):
    """Newest-first input: keep >=3 target durations, including short segments."""
    selected=[]
    duration=0
    for row in rows[:MAX_WINDOW]:
        selected.append(row)
        duration+=float(row['duration'])
        if len(selected)>=WINDOW and duration>=3*TARGET_DURATION:
            break
    return list(reversed(selected))


@contextmanager
def operation(action):
    token = OPERATION.set(action)
    try:
        yield
    finally:
        OPERATION.reset(token)


def integer(value, label, minimum=0, maximum=MAX_SEGMENTS):
    if type(value) is bool:
        raise ValueError(label + '无效。')
    try:
        number = int(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(label + '无效。') from None
    if str(number) != str(value) or not minimum <= number <= maximum:
        raise ValueError(label + '超出范围。')
    return number


def timestamp(value, label):
    if not isinstance(value, str):
        raise ValueError(label + '无效。')
    try:
        result = datetime.strptime(value, '%Y-%m-%d %H:%M:%S')
    except ValueError:
        raise ValueError(label + '须为站点时区的完整日期时间。') from None
    if result.strftime('%Y-%m-%d %H:%M:%S') != value:
        raise ValueError(label + '格式无效。')
    return result


def content(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            raise ValueError('课程内容无效。') from None
    keys = {'project', 'work', 'title', 'presenter', 'summary', 'starts_at', 'ends_at',
            'audience', 'review_due_on', 'rights_basis', 'rights_note', 'no_patient_information'}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError('课程字段不完整或包含额外字段。')
    result = {k: text(value[k], k, limit, blank) for k, limit, blank in (
        ('project', 140, False), ('work', 140, True), ('title', 200, False),
        ('presenter', 200, False), ('summary', 5000, False), ('rights_note', 3000, False))}
    start = timestamp(value['starts_at'], '开课时间')
    end = timestamp(value['ends_at'], '结束时间')
    if not 0 < (end - start).total_seconds() <= 12 * 3600:
        raise ValueError('单场课程须在12小时内结束。')
    from datetime import date
    try:
        due = date.fromisoformat(value['review_due_on'])
    except (ValueError, TypeError):
        raise ValueError('复核截止日期无效。') from None
    if due.isoformat() != value['review_due_on'] or not end.date() <= due or (due - end.date()).days > 1096:
        raise ValueError('复核日期须在课程结束日至其后三年范围内。')
    if value['audience'] not in ('Public', 'Whitelist') or value['rights_basis'] not in ('Original', 'Permission'):
        raise ValueError('须选择明确的观看范围及权属依据。')
    if value['no_patient_information'] is not True:
        raise ValueError('须明确核对直播内容和课程介绍不含可识别患者信息。')
    result.update({k: value[k] for k in keys - set(result)})
    return result


def probe_values(info):
    """Only local MPEG-TS H.264/AAC; never ingest a caller-provided URI/playlist."""
    try:
        streams = info['streams']
        video = [s for s in streams if s['codec_type'] == 'video']
        audio = [s for s in streams if s['codec_type'] == 'audio']
        duration = float(info['format']['duration'])
        valid = (info['format']['format_name'] == 'mpegts' and len(video) == 1 and len(audio) <= 1
                 and len(streams) == len(video) + len(audio) and video[0]['codec_name'] == 'h264'
                 and 0 < video[0]['width'] <= 1920 and 0 < video[0]['height'] <= 1080
                 and all(a['codec_name'] == 'aac' for a in audio)
                 and math.isfinite(duration) and 0.05 <= duration <= TARGET_DURATION)
        if not valid:
            raise ValueError()
        return dict(duration=duration, width=video[0]['width'], height=video[0]['height'])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ValueError('视频分片须为不超过10秒、1080p的 MPEG-TS/H.264，可含一轨 AAC 音频。') from None


def manifest(rows, ended=False):
    if not rows:
        raise ValueError('尚未收到可播放的直播信号。')
    lines = ['#EXTM3U', '#EXT-X-VERSION:3', f'#EXT-X-TARGETDURATION:{TARGET_DURATION}',
             '#EXT-X-MEDIA-SEQUENCE:' + str(rows[0]['sequence'])]
    if ended:
        lines.append('#EXT-X-PLAYLIST-TYPE:VOD')
    # The discontinuity sequence is the total before the first retained segment.
    lines.append('#EXT-X-DISCONTINUITY-SEQUENCE:' + str(rows[0]['discontinuity_before']))
    for row in rows:
        name = row['name']
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_-]{10,40}', name):
            raise ValueError('分片标识无效。')
        duration = float(row['duration'])
        if not math.isfinite(duration) or not 0.05 <= duration <= TARGET_DURATION:
            raise ValueError('分片时长无效。')
        if row['discontinuity']:
            lines.append('#EXT-X-DISCONTINUITY')
        lines += [f'#EXTINF:{duration:.6f},', '/api/method/rehab.live_public.segment?name=' + name]
    if ended:
        lines.append('#EXT-X-ENDLIST')
    return '\n'.join(lines) + '\n'
