"""Public same-origin clients with explicit robots and response checks."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
try:
    from protego import Protego
except ModuleNotFoundError as exc:
    if exc.name != 'protego':
        raise
    from pathlib import Path
    import sys
    deps=Path(__file__).resolve().parents[2]/'work'/'collector-deps'
    if not (deps/'protego'/'__init__.py').is_file():
        raise ModuleNotFoundError('请先用 python -m pip install -r requirements.txt 安装采集依赖') from exc
    sys.path.append(str(deps))
    from protego import Protego

from .sources import SourceError, market

AGENT = market.USER_AGENT
LIMIT = 16*1024*1024
# A reviewed, multi-hundred-page fund prospectus has a larger, bounded response.
DOCUMENT_LIMITS = {
    'https://notice.10jqka.com.cn/api/pdf/cea23689be182348.pdf':64*1024*1024,
    'https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/508031_20260331_4Y7N.pdf':64*1024*1024,
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, form, timeout):
    req=Request(url, data=urlencode(form).encode('ascii') if form else None,
                headers={'User-Agent':AGENT})
    try:
        with build_opener(NoRedirect).open(req, timeout=timeout) as response:
            if response.geturl()!=url:
                raise SourceError('拒绝跳转')
            limit=DOCUMENT_LIMITS.get(url,LIMIT)
            raw=response.read(limit+1)
            if len(raw)>limit:
                raise SourceError('公开页面超过单页限制')
            if raw.startswith(b'%PDF-'):
                return response.status, raw
            charset = response.headers.get_content_charset()
            codec = {None:'utf-8-sig', 'utf-8':'utf-8-sig', 'utf8':'utf-8-sig',
                     'gb2312':'gbk','gbk':'gbk','gb18030':'gb18030','us-ascii':'ascii'}.get(charset)
            if codec is None:
                raise SourceError(f'未支持的响应字符集 {charset}')
            return response.status, raw.decode(codec)
    except HTTPError as exc:
        exc.close()
        return exc.code, ''


class PublicClient:
    def __init__(self, base, cfg, transport=request, sleep=time.sleep):
        self.base=base
        self.timeout=cfg['timeoutSeconds']
        self.interval=max(2,cfg['intervalSeconds'])
        self.transport=transport
        self.sleep=sleep
        self.requests=0
        self.retries=0
        self.rules=None

    def _fetch(self,url,form=None):
        if self.requests:
            self.sleep(self.interval)
        self.requests+=1
        try:
            return self.transport(url,form,self.timeout)
        except (TimeoutError, URLError) as exc:
            # Never retry a sent form, an HTTP response, or a robots check.
            reason=exc.reason if isinstance(exc,URLError) else exc
            if form is not None or self.rules is None or not isinstance(reason,TimeoutError):
                raise
            self.sleep(max(10,2*self.interval))
            self.requests+=1
            self.retries+=1
            return self.transport(url,form,self.timeout)

    def _robots(self):
        status, text=self._fetch(self.base+'/robots.txt')
        if status in (404,410):
            text=''
        elif status!=200:
            raise SourceError(f'无法核对 robots.txt，HTTP {status}')
        elif not isinstance(text,str) or '<html' in text.lower() or '<!doctype' in text.lower():
            raise SourceError('robots.txt 被替换为网页，暂停访问')
        rules=Protego.parse(text)
        self.interval=max(self.interval,rules.crawl_delay(AGENT) or 0)
        rate=rules.request_rate(AGENT)
        if rate and rate.requests:
            self.interval=max(self.interval,rate.seconds/rate.requests)
        self.rules=rules

    def check(self,url):
        u=urlsplit(url)
        if u.scheme!='https' or u.netloc!=urlsplit(self.base).netloc or u.fragment:
            raise SourceError('只允许已配置站点的 HTTPS 地址')
        if self.rules is None:
            self._robots()
        if not self.rules.can_fetch(url,AGENT):
            raise SourceError('robots.txt 禁止访问，已停止')

    def get(self,url,form=None):
        self.check(url)
        status, text=self._fetch(url,form)
        if status!=200:
            raise SourceError(f'HTTP {status}，遇到跳转、访问限制或源站异常，停止采集')
        if not text.strip():
            raise SourceError('空白响应，停止采集')
        return text

    def json(self,url,form=None):
        try:
            obj=json.loads(self.get(url,form))
        except json.JSONDecodeError as exc:
            raise SourceError('响应不是有效 JSON，遇到验证页面或结构变化') from exc
        if not isinstance(obj,dict):
            raise SourceError('预期 JSON 对象，源站结构已变化')
        return obj
