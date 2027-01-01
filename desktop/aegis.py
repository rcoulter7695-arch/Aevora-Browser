# Copyright © 2026 Randall Coulter — GPL-3.0
import sys, os, re, time
if sys.platform.startswith("linux"):
    os.environ["MESA_SHADER_CACHE_DISABLE"]="true"
    os.environ["__GL_SHADER_DISK_CACHE"]="0"
from urllib.parse import quote_plus
from PyQt6.QtCore import QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QShortcut, QKeySequence
from PyQt6.QtWidgets import (QApplication,QMainWindow,QTabWidget,QLineEdit,
                             QToolBar,QLabel,QPushButton)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import (QWebEngineProfile,QWebEnginePage,
    QWebEngineSettings,QWebEngineUrlRequestInterceptor)
from update import load_rules,load_scriptlet_rules,target

import json
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import (QDialog,QInputDialog,QListWidget,QListWidgetItem,QFormLayout,
 QVBoxLayout,QHBoxLayout,QCheckBox,QSpinBox,QDialogButtonBox,QMessageBox)
HOME='https://duckduckgo.com/'
# Protection presets change network, script and fingerprint settings only.
# Cookie rules and saved-site permissions stay under the user's control.
PROTECTION_PRESETS={
    'Balanced':{'ads':True,'ytfilter':True,'clean':True,'rtc':True,'noGL':False,
                'js':True,'images':True,'loginPrompts':True,'suggest':True,
                'refreshFilters':True,'aiCompat':False,'ytlogin':False},
    'Strict':{'ads':True,'ytfilter':True,'clean':True,'rtc':True,'noGL':True,
              'js':True,'images':True,'loginPrompts':True,'suggest':False,
              'refreshFilters':True,'aiCompat':False,'ytlogin':False},
    'Maximum':{'ads':True,'ytfilter':True,'clean':True,'rtc':True,'noGL':True,
               'js':False,'images':True,'loginPrompts':False,'suggest':False,
               'refreshFilters':True,'aiCompat':False,'ytlogin':False},
}
def valid(raw):
    u=QUrl(raw,QUrl.ParsingMode.StrictMode)
    return u.isValid() and u.scheme()=='https' and bool(u.host()) and not u.userInfo()

def home_url(prefs):
    raw=prefs.value('home','')
    if isinstance(raw,str):
        raw=raw.strip()
        if raw and valid(raw):
            return raw
    return HOME

def destination(raw):
    s = raw.strip()
    if not s:
        return None
    if re.match(r'(?i)^https?://',s) or ('.' in s and not re.search(r'\s',s)):
        url = QUrl(re.sub('^http://','https://',s,flags=re.I)
                   if '://' in s else 'https://'+s, QUrl.ParsingMode.StrictMode)
        if url.scheme()=='https' and url.isValid() and url.host() and not url.userInfo():
            return url
        return None
    if re.match(r'^[a-zA-Z][\w+.-]*:',s):
        return None
    return QUrl('https://duckduckgo.com/?q='+quote_plus(s))

def cookie_allowed(req,compat):
    if not req.thirdParty:
        return True
    if not compat:
        return False
    def site(url):
        if url.scheme()!='https' or url.port(443)!=443 or url.userInfo():
            return None
        if url.host() in ('youtube.com','www.youtube.com','music.youtube.com','m.youtube.com'):
            return 'video'
        if url.host()=='accounts.google.com':
            return 'login'
        return None
    return (site(req.firstPartyUrl),site(req.origin)) in (('video','login'),('login','video'),('video','video'))

def auth_cookie(req):
    """Allow essential Google sign-in cookies as third-party. Never analytics.

    Both sides must be plain HTTPS on port 443. The first party must be a
    real HTTPS site; insecure pages do not get the exception."""
    if not req.thirdParty:
        return True
    first=req.firstPartyUrl
    if first.scheme()!='https' or first.port(443)!=443 or first.userInfo() or not first.host():
        return False
    url=req.origin
    if url.scheme()!='https' or url.port(443)!=443 or url.userInfo() or not url.host():
        return False
    if url.host()=='accounts.google.com':
        path=url.path()
        if path.startswith('/gsi/log'):
            return False
        return path.startswith(('/gsi/','/o/oauth2/','/signin/','/v3/signin/'))
    return url.host()=='accounts.youtube.com'

def verification_origin(url):
    """Return the verification provider key for a CAPTCHA/Cloudflare endpoint.

    Only exact HTTPS hosts and paths are accepted. Logging, analytics,
    look-alike hosts and non-443 ports return None."""
    if url.scheme()!='https' or url.port(443)!=443 or url.userInfo() or not url.host():
        return None
    host=url.host().lower(); path=url.path()
    if host=='challenges.cloudflare.com':return 'turnstile'
    if host in ('www.google.com','google.com','recaptcha.net','www.recaptcha.net'):
        return 'recaptcha' if path.startswith('/recaptcha/') else None
    if host in ('www.gstatic.com','ssl.gstatic.com'):
        return 'recaptcha' if path.startswith('/recaptcha/') else None
    if host=='hcaptcha.com' or host.endswith('.hcaptcha.com'):return 'hcaptcha'
    return None

def verification_path(url):
    """First-party Cloudflare challenge platform paths on a plain HTTPS site."""
    return (url.scheme()=='https' and url.port(443)==443 and not url.userInfo()
            and bool(url.host()) and url.path().startswith('/cdn-cgi/challenge-platform/'))

def verification_cookie(req):
    """Allow third-party cookies for known CAPTCHA providers on HTTPS sites.

    "Block all cookies" and per-site deny rules still take priority in
    policy(). Only exact provider hosts/paths over HTTPS are accepted."""
    if not req.thirdParty:
        return True
    first=req.firstPartyUrl
    if first.scheme()!='https' or first.port(443)!=443 or first.userInfo() or not first.host():
        return False
    return verification_origin(req.origin) is not None

_AI_SITES={
    'chatgpt.com':{'chatgpt.com','www.chatgpt.com','auth.openai.com','auth0.openai.com','auth.chatgpt.com','cdn.oaistatic.com','api.oaistatsig.com','ws.chatgpt.com'},
    'claude.ai':{'claude.ai','www.claude.ai','claude.com','www.claude.com','sso.claude.com','platform.claude.com','assets-proxy.anthropic.com','statsig.anthropic.com','s-cdn.anthropic.com','api.anthropic.com'},
}
def ai_site(url):
    if url.scheme()!='https' or url.port(443)!=443 or url.userInfo():return None
    host=url.host()
    if host in ('claude.com','www.claude.com','sso.claude.com'):return 'claude.ai'
    for root in _AI_SITES:
        if host in (root,'www.'+root):return root
    return None

def login_page(url):
    return (url.scheme()=='https' and not url.userInfo() and url.port(443)==443 and
            ((url.host()=='github.com' and url.path().split('/')[1:2] in (['login'],['session'],['sessions'],['signup']))
            or (url.host() in ('claude.ai','www.claude.ai','claude.com','www.claude.com') and url.path().startswith(('/login','/oauth/')))
            or url.host()=='accounts.google.com'))

def google_identity(url):
    return (url.scheme()=='https' and url.host()=='accounts.google.com'
            and url.port(443)==443 and not url.userInfo())

def consent_resource(source,url):
    if not google_identity(source) or url.scheme()!='https' or url.port(443)!=443 or url.userInfo():
        return False
    if google_identity(url):
        return url.path().startswith(('/_/','/signin/','/v3/signin/','/o/oauth2/','/gsi/')) and not url.path().startswith('/gsi/log')
    return url.host() in ('www.gstatic.com','ssl.gstatic.com','accounts.gstatic.com') and url.path().startswith(('/_/','/accounts/','/recaptcha/','/signin/'))

def ai_resource(source,url):
    root=ai_site(source)
    return bool(root and url.scheme() in ('https','wss') and url.port(443)==443 and not url.userInfo()
        and (url.host() in _AI_SITES[root] or url.host()=='challenges.cloudflare.com'))

from collections import Counter, deque

# Store only fixed categories, never URLs, parameters or console text.
def consent_category(url):
    if url.path().lower().rstrip('/') in ('/log','/gsi/log','/gen_204','/generate_204'):
        return 'Logging or connectivity'
    if google_identity(url):return 'Google Accounts'
    if url.host() in ('www.gstatic.com','ssl.gstatic.com','apis.google.com','accounts.gstatic.com'):
        return 'Google scripts or assets'
    if url.host() in ('www.google.com','play.google.com','accounts.youtube.com'):
        return 'Other Google services'
    return 'Other domains'

def sign_error_type(message):
    msg=message.lower()
    for name,words in [
        ('Filter',['err_blocked_by_client']),
        ('Popup messaging',['postmessage','cross-origin-opener','window.opener']),
        ('Storage',['cookie','storage','indexeddb']),
        ('Network',['failed to fetch','err_','networkerror','cors']),
        ('Policy',['securityerror','content security policy','refused to']),
        ('Script',['typeerror','referenceerror','syntaxerror'])]:
        if any(word in msg for word in words):return name
    return 'Other'

def google_popup_request(source,url):
    return (google_identity(source) and url.scheme()=='https' and url.port(443)==443
            and not url.userInfo() and url.host() in ('accounts.google.com','accounts.gstatic.com',
            'www.gstatic.com','ssl.gstatic.com','apis.google.com','www.google.com','play.google.com'))

class Guard(QWebEngineUrlRequestInterceptor):
    blocked = pyqtSignal()
    detail=pyqtSignal(str,str)
    exceptions=frozenset()
    DECISION_CACHE_LIMIT=8192
    def __init__(self,parent):
        super().__init__(parent)
        self.google_counts=Counter()
        self.login_windows=set()
        self.enabled=True
        self.ai=False
        self.youtube=True
        self._decisions={}
        self.recent_navigation=deque(maxlen=32)
        data=target.read_text(encoding='utf8')
        self.engine = load_rules(data)
        try:self.scriptlet_rules=load_scriptlet_rules(data)
        except Exception:self.scriptlet_rules=[]
    def clear_cache(self):
        self._decisions.clear()
    def denies(self,url,source,kind):
        if url.scheme() in ('http','ws','file','ftp'):
            return True
        if not self.enabled or url.scheme() not in ('https','wss'):
            return False
        key=(url,source,kind,self.ai,self.youtube,self.exceptions,id(self.engine))
        try:
            return self._decisions[key]
        except KeyError:
            pass
        result=self._decide(url,source,kind)
        if len(self._decisions)>=self.DECISION_CACHE_LIMIT:
            self._decisions.clear()
        self._decisions[key]=result
        return result
    def _decide(self,url,source,kind):
        if source.scheme()=='https' and source.port(443)==443 and source.host() in self.exceptions:return False
        # Narrow verification compatibility: CAPTCHA and Cloudflare challenge
        # endpoints must not be broken by filter lists or tracker rules.
        if kind!='mainframe' and verification_origin(url):return False
        if verification_path(url):return False
        if kind!='mainframe' and tracker(source.host(),url.host()):return True
        if self.youtube and url.host() in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com','www.youtube-nocookie.com','youtube-nocookie.com') and url.path().startswith(('/pagead/','/api/stats/ads/','/youtubei/v1/player/ad_break')):
            return True
        if login_page(source) and url.scheme()=='https' and url.port(443)==443 and not url.userInfo():
            if source.host()=='github.com' and url.host()=='github.githubassets.com' and url.path().startswith('/assets/'):return False
            if google_identity(source) and consent_resource(source,url):return False
            if google_identity(url) and url.path().startswith(('/gsi/','/v3/signin/')) and not url.path().startswith('/gsi/log'):return False
        if self.ai and consent_resource(source,url):return False
        if (self.ai and ai_site(source) and google_identity(url)
                and url.path().startswith('/gsi/') and not url.path().startswith('/gsi/log')):
            return False
        if self.ai and ai_resource(source,url) and not url.path().startswith(('/backend-api/bazaar/','/ces/v1/telemetry/','/sentry')):
            return False
        typ = {'mainframe':'document','subframe':'subdocument','xhr':'xmlhttprequest',
               'favicon':'image','worker':'script'}.get(kind,kind)
        return self.engine.check_network_urls(url.toString(QUrl.ComponentFormattingOption.FullyEncoded),
                   source.toString() if source.host() else url.toString(),typ).matched
    def interceptRequest(self,info):
        kind = info.resourceType().name.removeprefix('ResourceType').lower()
        source,url=info.firstPartyUrl(),info.requestUrl()
        if kind=='mainframe':
            try:self.recent_navigation.append((time.monotonic(),url.toString()))
            except Exception:pass
        denied=self.denies(url,source,kind)
        if denied and google_identity(source):
            allow=self.ai and bool(self.login_windows) and google_popup_request(source,url)
            self.google_counts[('Allowed' if allow else 'Blocked')+' • '+consent_category(url)]+=1
            if allow:denied=False
        if denied:
            info.block(True)
            if google_identity(info.firstPartyUrl()):
                self.consent_blocks=getattr(self,'consent_blocks',0)+1
            self.detail.emit(source.host() or 'Other',url.host() or 'Local')
            self.blocked.emit()
        elif info.requestUrl().scheme()=="https":
            info.setHttpHeader(b"Sec-GPC", b"1")

from transfers import Transfers,DownloadButton
class AddressBar(QLineEdit):
    """Select on the first plain click while preserving native text editing."""
    _mouse_focus=False
    _press=None

    def focusInEvent(self,event):
        self._mouse_focus=event.reason()==Qt.FocusReason.MouseFocusReason
        super().focusInEvent(event)

    def focusOutEvent(self,event):
        self._mouse_focus=False
        self._press=None
        super().focusOutEvent(event)

    def mousePressEvent(self,event):
        self._press=None
        if (self._mouse_focus and event.button()==Qt.MouseButton.LeftButton
                and event.modifiers()==Qt.KeyboardModifier.NoModifier):
            self._press=event.position().toPoint()
        self._mouse_focus=False
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._press is not None and (event.position().toPoint()-self._press).manhattanLength()>=QApplication.startDragDistance():
            self._press=None
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        start=self._press
        self._press=None
        super().mouseReleaseEvent(event)
        if (start is not None and event.button()==Qt.MouseButton.LeftButton
                and (event.position().toPoint()-start).manhattanLength()<QApplication.startDragDistance()
                and self.hasFocus() and not self.hasSelectedText()):
            self.selectAll()

from PyQt6.QtWebEngineCore import QWebEngineLoadingInfo
from collections import deque

TRACKERS='clarity.ms hotjar.com hotjar.io mouseflow.com fullstory.com doubleclick.net google-analytics.com adsrvr.org adroll.com criteo.net quantserve.com smartlook.com scorecardresearch.com'.split()
def tracker(source,target):
    if not source:return False
    a,b='.'+source.rstrip('.'),'.'+target.rstrip('.')
    return any(b.endswith('.'+d) and not a.endswith('.'+d) for d in TRACKERS)

def workspace_document(url):
    if url.scheme()!='https' or url.port(443)!=443 or url.userInfo():return False
    path=url.path()
    return ((url.host()=='docs.google.com' and path.startswith(('/spreadsheets/','/document/','/presentation/')))
            or (url.host()=='drive.google.com' and path.startswith('/file/d/') and path.endswith('/view')))

def gmail_preview(url):
    # Gmail opens the attachment projector with a same-document hash change.
    from PyQt6.QtCore import QUrlQuery
    if (url.scheme()!='https' or url.host()!='mail.google.com' or url.port(443)!=443
            or url.userInfo() or not url.path().startswith('/mail/')):
        return False
    query=url.fragment(QUrl.ComponentFormattingOption.FullyEncoded).partition('?')[2]
    return QUrlQuery(query).queryItemValue('projector')=='1'

def vendor_site(url):
    return (url.scheme()=='https' and url.host()=='vendorsuite.drhorton.com'
            and url.port(443)==443 and not url.userInfo())

def vendor_blob(url):
    return url.scheme()=='blob' and vendor_site(QUrl(url.toString()[5:]))

def blank_page(url):
    return url.toString(QUrl.UrlFormattingOption.RemoveFragment)=='about:blank'

def load_label(url):
    if google_identity(url):return 'Google Accounts'
    if ai_site(url):return 'AI site'
    if blank_page(url):return 'Blank page'
    if url.scheme()=='https':return 'Other HTTPS'
    if url.scheme()=='http':return 'HTTP'
    return 'Other scheme'

def safe_target(url):
    """Host and a known fixed sign-in path, never query, fragment or user info."""
    host=url.host() or ('about' if url.scheme()=='about' else 'Local')
    path=url.path()
    if path.startswith(('/login','/o/oauth2','/v3/signin','/signin','/gsi','/oauth','/api/auth','/auth','/session','/cdn-cgi/')):
        return (host+path)[:72]
    return host

CLAUDE_TRUSTED=frozenset(['claude.ai','www.claude.ai','claude.com','www.claude.com',
    'sso.claude.com','platform.claude.com','accounts.google.com'])
CLAUDE_HOSTS=frozenset(['claude.ai','www.claude.ai','claude.com','www.claude.com',
    'sso.claude.com','platform.claude.com'])

def claude_cookie_domain(domain):
    d=(domain or '').lower().lstrip('.')
    return d in CLAUDE_HOSTS or d.endswith('.claude.ai') or d.endswith('.claude.com')

def watch_cookies(profile,known=None):
    """Track cookie identities and Claude start-cookie lifecycle. Never store values."""
    if hasattr(profile,'cookie_identities'):return profile.cookie_identities
    known=known if known is not None else set()
    profile.cookie_identities=known
    profile.cookie_attrs={}
    profile.auth_events=deque(maxlen=40)
    profile.auth_marks=set()
    def identity(c):return (c.domain(),c.path(),bytes(c.name()))
    def added(c):
        ident=identity(c);known.add(ident)
        profile.cookie_attrs[ident]=(c.isSecure(),c.isHttpOnly())
        if bytes(c.name())==b'__Host-google-start' and claude_cookie_domain(c.domain()):
            profile.auth_marks.add(ident)
            profile.auth_events.append(('added',time.monotonic()))
    def removed(c):
        ident=identity(c);known.discard(ident);profile.cookie_attrs.pop(ident,None)
        if bytes(c.name())==b'__Host-google-start' and claude_cookie_domain(c.domain()):
            profile.auth_marks.discard(ident)
            profile.auth_events.append(('removed',time.monotonic()))
    jar=profile.cookieStore()
    jar.cookieAdded.connect(added)
    jar.cookieRemoved.connect(removed)
    return known

def google_signin_flow(url):
    """Return a fixed flow label for a Google sign-in popup. No URL or values."""
    if not google_identity(url):return 'Other'
    from PyQt6.QtCore import QUrlQuery
    q=QUrlQuery(url)
    redirect=q.queryItemValue('redirect_uri',QUrl.ComponentFormattingOption.FullyDecoded)
    if q.queryItemValue('gsiwebsdk') or redirect in ('gis_transform','https://accounts.google.com/gsi/transform'):
        return 'Google Identity Services'
    if redirect=='https://claude.ai/login/popup-google-auth':return 'Claude custom popup'
    return 'Google sign-in'

def callback_params(url):
    """Allowed query key names for Claude's callback, never values."""
    if url.host() not in ('claude.ai','www.claude.ai','claude.com','www.claude.com'):return ''
    if url.path()!='/login/popup-google-auth':return ''
    from PyQt6.QtCore import QUrlQuery
    keys={k for k,_ in QUrlQuery(url).queryItems(QUrl.ComponentFormattingOption.FullyDecoded)}
    found=[k for k in ('code','state','error') if k in keys]
    return ','.join(found) if found else 'none'

def load_result(info):
    status=info.status()
    states=QWebEngineLoadingInfo.LoadStatus
    if status==states.LoadStartedStatus:return 'Loading'
    if status==states.LoadSucceededStatus:return 'Loaded'
    code=info.errorCode()
    domain=info.errorDomain()
    if status==states.LoadStoppedStatus or code==-3:return 'Stopped or replaced'
    if code==-10:return 'Access denied (-10)'
    if code==-20:return 'Blocked by client (-20)'
    category=domain.name.replace('ErrorDomain','').replace('HttpStatusCodeDomain','HTTP status')
    if domain==QWebEngineLoadingInfo.ErrorDomain.CertificateErrorDomain:category='Certificate'
    if domain==QWebEngineLoadingInfo.ErrorDomain.NoErrorDomain:category='Unspecified'
    return f'{category} failure ({code})'

def trusted_origin(url,sites):
    return url.scheme()=='https' and url.port(443)==443 and not url.userInfo() and url.host() in sites

def trust_policy(sites,rule,denied):
    def allow(req):
        return (rule!=2 and req.firstPartyUrl.host() not in denied and req.origin.host() not in denied
                and trusted_origin(req.firstPartyUrl,sites) and trusted_origin(req.origin,sites))
    return allow

class Page(QWebEnginePage):
    magnet=pyqtSignal(str)
    def javaScriptConsoleMessage(self,level,message,line,source):
        if not getattr(self,'auth_popup',False):
            return super().javaScriptConsoleMessage(level,message,line,source)
        # Never log raw sign-in messages, tokens, account details or URLs.
        if level==self.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.sign_errors+=1
            self.errors_by_type[sign_error_type(message)]+=1
    def accept_auth(self,url):
        if getattr(self,'auth_popup',False):
            self.settings().setAttribute(QWebEngineSettings.WebAttribute.ReadingFromCanvasEnabled,
                bool(self.ai_enabled() and (google_identity(url) or ai_site(url))))
    def acceptNavigationRequest(self,url,kind,main):
        if main and hasattr(self,"trusted") and not (trusted_origin(url,self.trusted) or blank_page(url)):
            if getattr(self,'auth_popup',False):
                if hasattr(self,'steps'):self.steps.append(load_label(url)+' • navigation refused')
                if hasattr(self,'nav_trace'):self.nav_trace.append('Trusted profile refused '+load_label(url)+' • '+safe_target(url))
            return False
        if main and url.scheme()=='magnet' and kind==self.NavigationType.NavigationTypeLinkClicked:
            self.magnet.emit(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
            return False
        if main and getattr(self,'vendor_child',False):
            if blank_page(url) or vendor_blob(url):return True
        if main and vendor_blob(url) and vendor_site(self.url()):return True
        if main and url.scheme()=='https':
            if not vendor_site(url):self.vendor_child=False
            if vendor_site(url) or getattr(self,'vendor_access',False):
                self.vendor_access=vendor_site(url)
                self.settings().setAttribute(QWebEngineSettings.WebAttribute.ReadingFromCanvasEnabled,self.vendor_access)
        if main:self.accept_auth(url)
        if main and (getattr(self,'auth_popup',False) or getattr(self,'opened_window',False)) and blank_page(url):
            return True
        if main:
            ok=url.scheme()=='https' and bool(url.host()) and not url.userInfo()
            if not ok and getattr(self,'auth_popup',False):
                self.steps.append(load_label(url)+' • navigation refused')
            return ok
        return url.scheme() in ('https','about','data','blob')

from bookmark_ui import BookmarkUI
from pairing import Pairing
from player import VideoOptions
from features import Features,clean,hosts
from navigation import Navigation
class Window(QMainWindow,BookmarkUI,Pairing,VideoOptions,Features,Navigation):
    filter_done=pyqtSignal(object)
    pair_event=pyqtSignal(object)
    def __init__(self,external=None):
        super().__init__()
        self.setWindowTitle('Aevora  •  Private session')
        available=self.screen().availableGeometry()
        self.resize(min(1220,int(available.width()*.9)),min(780,int(available.height()*.88)))
        self.restore_maximized=True
        QShortcut(QKeySequence('F11'),self).activated.connect(self.toggle_fullscreen)
        self.prefs=QSettings('Aegis','Browser')
        # Old RC13 and early RC14 profiles can keep startup=false from an
        # earlier settings save. Load the saved homepage once for those
        # profiles, then honor later user changes.
        if not self.prefs.value('startupHomeRC14',False,type=bool):
            if self.prefs.value('windowControls078',False,type=bool) and self.prefs.contains('startup'):
                self.prefs.setValue('startup',True)
            self.prefs.setValue('startupHomeRC14',True)
            self.prefs.sync()
        if not self.prefs.value('windowControls078',False,type=bool):
            if self.prefs.value('startupWindow')!='Windowed':
                self.prefs.setValue('startupWindow','Maximized')
            self.prefs.setValue('windowControls078',True)
            self.prefs.sync()
        # RC15 and earlier profiles can keep startup=false even when the user
        # saved a homepage. Restore the homepage default once for those
        # profiles. Later deliberate changes are respected.
        if not self.prefs.value('startupHomeRC16',False,type=bool):
            if self.prefs.contains('startup'):
                self.prefs.setValue('startup',True)
            self.prefs.setValue('startupHomeRC16',True)
            self.prefs.sync()
        self.exit_full=QPushButton('Exit full screen  •  F11')
        self.exit_full.clicked.connect(self.toggle_fullscreen)
        self.statusBar().addPermanentWidget(self.exit_full)
        self.exit_full.hide()
        self.check_login=QPushButton('Sign-in check')
        self.check_login.clicked.connect(self.sign_report)
        self.statusBar().addPermanentWidget(self.check_login)
        self.check_login.hide()
        self.statusBar().messageChanged.connect(self.refresh_status)
        self.refresh_status()
        if not self.prefs.value('memoryDefault080',False,type=bool):
            self.prefs.setValue('remember',False)
            if self.prefs.value('privacy')!='Custom':self.prefs.setValue('privacy','Standard Private')
            self.prefs.setValue('memoryDefault080',True)
            self.prefs.sync()
        self.remembered={}
        self.keep_sites=self.prefs.value('remember',False,type=bool)
        self.profile=QWebEngineProfile('AegisSaved',self) if self.keep_sites else QWebEngineProfile(self)
        if self.keep_sites:
            self.setWindowTitle('Aevora  •  Saved session')
            self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)
        else:
            self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
            self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        # Bound the HTTP cache: reuse connections/resources without unbounded RAM.
        try:
            self.profile.setHttpCacheMaximumSize(64*1024*1024 if self.profile.isOffTheRecord() else 256*1024*1024)
        except Exception:
            pass
        self.transfers=Transfers(self)
        self.profile.downloadRequested.connect(self.transfers.download)
        self.jar=self.profile.cookieStore()
        self.cookies=watch_cookies(self.profile)
        self.jar.loadAllCookies()
        self.guard=Guard(self.profile)
        self.profile.setUrlRequestInterceptor(self.guard)
        attr=QWebEngineSettings.WebAttribute
        for key in (attr.JavascriptCanOpenWindows,attr.LocalContentCanAccessFileUrls,
                    attr.AllowRunningInsecureContent,attr.ReadingFromCanvasEnabled,attr.JavascriptCanAccessClipboard,attr.DnsPrefetchEnabled):
            self.profile.settings().setAttribute(key,False)
        self.profile.settings().setAttribute(attr.WebRTCPublicInterfacesOnly,True)
        from slim import Pages
        self.tabs=Pages(self)
        if not self.prefs.contains('slimLayoutRC3'):
            self.prefs.setValue('slimLayoutRC3',True)
            self.prefs.setValue('bookmarkBar',False)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.currentChanged.connect(self.sync)
        self.tabs.tabCloseRequested.connect(self.remove)
        self.setCentralWidget(self.tabs)
        bar=QToolBar()
        bar.setObjectName("addressTools")
        bar.setMovable(False)
        self.addToolBar(bar)
        from PyQt6.QtGui import QIcon
        icon=QIcon(os.path.join(os.path.dirname(__file__),"aegis.png"))
        self.setWindowIcon(icon)
        self.address=AddressBar()
        self.address.setPlaceholderText('Search DuckDuckGo or enter an HTTPS address')
        self.address.returnPressed.connect(self.go)
        for label,func,key in [('←',lambda:self.view().back(),'Alt+Left'),
                               ('→',lambda:self.view().forward(),'Alt+Right'),
                               ('↻',lambda:self.view().reload(),'Ctrl+R'),
                               ('Home',self.home,'Alt+Home')]:
            button=QPushButton(label)
            QShortcut(QKeySequence(key),self).activated.connect(lambda fn=func:fn())
            button.clicked.connect(func)
            bar.addWidget(button)
        bar.addWidget(self.address)
        self.install_video_menu(bar)
        for label,func,key in [('☆',self.star,'Ctrl+D'),('Bookmarks',self.bookmarks,'Ctrl+Shift+O'),('Downloads',self.transfers.panel,'Ctrl+J'),('Settings',self.settings_dialog,'Ctrl+,')]:
            if label=='Downloads':
                b=self.transfers.arrow=DownloadButton(label)
            else:b=QPushButton(label)
            b.setToolTip(('Save bookmark' if label=='☆' else label)+' • '+key)
            if label=='Bookmarks':self.init_bookmarks(b)
            else:b.clicked.connect(func)
            QShortcut(QKeySequence(key),self).activated.connect(func)
            bar.addWidget(b)
        self.count=0
        from PyQt6.QtCore import QSize
        self.badge=QPushButton(icon,'0')
        self.badge.setIconSize(QSize(21,21))
        self.badge.setAccessibleName('Aevora Shield')
        self.badge.clicked.connect(self.shield_dialog)
        self.badge.setToolTip('Aevora Shield • Ctrl+Shift+S • Session total including insecure requests')
        bar.insertWidget(bar.actions()[bar.actions().index(next(a for a in bar.actions() if bar.widgetForAction(a)==self.address))+1],self.badge)
        self.stats={}
        self.guard.detail.connect(self.record)
        self.guard.blocked.connect(self.bump)
        for key,func in [('Ctrl+L',self.focus_address),('Ctrl+W',lambda:self.remove(self.tabs.currentIndex())),
                         ('F5',lambda:self.view().reload()),('Escape',self.escape)]:
            QShortcut(QKeySequence(key),self).activated.connect(func)
        self.setStyleSheet("""
        QDialog,QMainWindow,QToolBar,QTabWidget::pane,QTabBar{background:#101d26;border:none}
        QCheckBox,QListWidget,QSpinBox{color:white;background:#203441;padding:5px}
        QToolBar{padding:8px;spacing:5px}
        QLabel{color:#67e2c5;font:bold 14px sans-serif}
        QLineEdit,QPushButton,QTabBar::tab{background:#203441;color:#eff8ff;
         padding:9px;border:1px solid transparent;border-radius:7px;font:14px sans-serif}
        QLineEdit:focus{border-color:#67e2c5}
        QPushButton:hover,QTabBar::tab:selected{background:#325565}
        QWidget#tabStrip,QTabBar{background:#0b151e}
        QTabBar::tab{min-width:106px;max-width:205px;margin:1px 2px;padding:5px 10px;font-size:13px;border-radius:6px;background:transparent;color:#a4b9c7}
        QTabBar::tab:hover{background:#203441;color:#eff8ff}
        QTabBar::tab:selected{background:#263d4b;color:#eff8ff}
        QToolBar#addressTools{padding:3px 6px;spacing:3px}
        QToolBar#addressTools QPushButton,QToolBar#addressTools QLineEdit,QStatusBar QPushButton{
            padding:3px 7px;min-height:21px;font-size:13px;border-radius:5px}
        QToolBar#addressTools QLineEdit{padding:3px 10px;font-size:14px;background:#08141c;border-radius:9px}
        QToolBar#addressTools QLabel{font-size:13px}
        QStatusBar{background:#101d26;color:white}
        """)
        QShortcut(QKeySequence('F1'),self).activated.connect(self.about)
        QShortcut(QKeySequence('Ctrl+Shift+L'),self).activated.connect(self.passwords)
        QShortcut(QKeySequence('Ctrl+P'),self).activated.connect(self.print_current)
        self.extras(bar)
        self.navigation_init()
        self.apply_settings()
        self.open_startup(external)
        self.auto_import()
        from PyQt6.QtCore import QTimer
        self.session=None
        self.sync_busy=False
        self.epoch=0
        self.cloud_state='Signed out'
        self.finishedSync.connect(self.cloud_done)
        self.cloud_timer=QTimer(self)
        self.cloud_timer.timeout.connect(lambda:self.cloud_start() if not QApplication.activeModalWidget() else None)
        self.cloud_timer.start(60000)
        self.pair_init()
        self.login_actions()
    finishedSync=pyqtSignal(object)
    def snapshot(self):
        data={'link:'+url:title for url,title in self.saved().items()}
        data['home']=home_url(self.prefs)
        data['zoom']=str(self.prefs.value('zoom',100,type=int))
        for k in ('startup','newtab','ads','js','images'):
            data[k]=str(self.prefs.value(k,True,type=bool)).lower()
        return data
    def cloud_dialog(self):
        d=QDialog(self)
        d.setWindowTitle('Aevora • Account and sync')
        d.resize(520,360)
        form=QFormLayout(d)
        form.addRow(QLabel(self.cloud_state))
        if self.session:
            form.addRow(QLabel('Signed in as '+self.session[1]+'\n'+self.session[0]))
            sync=QPushButton('Sync now')
            sync.clicked.connect(lambda:(d.accept(),self.cloud_start()))
            form.addRow(sync)
            logout=QPushButton('Sign out and keep local data')
            def leave():
                self.session=None
                self.epoch+=1
                self.cloud_state='Signed out'
                d.accept()
                self.statusBar().showMessage(self.cloud_state,4000)
            logout.clicked.connect(leave)
            form.addRow(logout)
        elif not self.sync_busy:
            fields=[]
            for label in ['HTTPS server','Username','Passphrase','Invitation code']:
                value=QLineEdit()
                if len(fields)>1:value.setEchoMode(QLineEdit.EchoMode.Password)
                form.addRow(label,value)
                fields.append(value)
            fields[0].setPlaceholderText('https://sync.yourdomain.com')
            fields[0].setText(self.prefs.value('syncOrigin',''))
            fields[1].setText(self.prefs.value('syncUser',''))
            fields[2].setPlaceholderText('14+ characters • no password recovery')
            fields[3].setPlaceholderText('Only for account creation')
            form.addRow(QLabel('Sync merges this profile with the account. Local data remains\nafter sign-out. Use a private server you trust.'))
            def connect(create):
                origin,user,pw,code=[f.text() for f in fields]
                d.accept()
                self.cloud_start((origin.strip().rstrip('/').lower(),user,pw),code.strip() if create else None)
            for label,create in [('Sign in and merge','no'),('Create account and sync','yes')]:
                b=QPushButton(label)
                b.clicked.connect(lambda checked,x=create:connect(x=='yes'))
                form.addRow(b)
        form.addRow(QLabel('While signed in, sync runs every minute. Sign in again after restart.'))
        close=QPushButton('Close')
        close.clicked.connect(d.reject)
        form.addRow(close)
        d.exec()
    def cloud_start(self,credentials=None,invite=None):
        if self.sync_busy or (not credentials and not self.session):return
        import threading
        self.sync_busy=True
        self.cloud_state='Syncing…'
        self.statusBar().showMessage(self.cloud_state,4000)
        current=self.session
        epoch=self.epoch
        snapshot=self.snapshot()
        baseline=self.prefs.value('syncBase','')
        identity=(self.prefs.value('syncOrigin',''),self.prefs.value('syncUser',''))
        def task():
            try:
                import vault
                try:
                    session=vault.account(*credentials) if credentials else current
                    base=None
                    if baseline and identity==session[:2] and invite is None:
                        base=vault.decrypt(session[3],baseline)
                    result=vault.exchange(session,snapshot,base,invite)
                    payload=(session,result,vault.encrypt(session[3],result))
                except vault.Problem as exc:payload=str(exc)
            except Exception:payload='Sync failed. Check server, connection, and passphrase.'
            try:self.finishedSync.emit((epoch,snapshot,payload))
            except RuntimeError:pass
        threading.Thread(target=task,daemon=True).start()
    def cloud_done(self,event):
        from datetime import datetime
        import vault
        epoch,snapshot,payload=event
        self.sync_busy=False
        if epoch!=self.epoch:return
        if isinstance(payload,str):
            self.cloud_state=payload
        else:
            self.session,result,encrypted=payload
            self.prefs.setValue('syncOrigin',self.session[0])
            self.prefs.setValue('syncUser',self.session[1])
            self.prefs.setValue('syncBase',encrypted)
            values=vault.combine(self.snapshot(),snapshot,result)
            marks={k[5:]:v for k,v in values.items() if k.startswith('link:') and valid(k[5:])}
            self.prefs.setValue('marks',json.dumps(marks))
            for k,v in values.items():
                if k=='home' and valid(v):self.prefs.setValue(k,v)
                elif k=='zoom':self.prefs.setValue(k,int(v))
                elif k in ('startup','newtab','ads','js','images'):self.prefs.setValue(k,v=='true')
            self.prefs.sync()
            self.apply_settings()
            self.refresh_shelf()
            self.cloud_state='Last synced at '+datetime.now().strftime('%H:%M:%S')
        self.statusBar().showMessage(self.cloud_state,12000)
    def privacy(self):
        from PyQt6.QtWidgets import QComboBox
        d=QDialog(self)
        d.setWindowTitle('Privacy & cookies')
        f=QFormLayout(d)
        mode=QComboBox()
        mode.addItems(['Standard Private','Remember logins','Custom'])
        mode.setCurrentText(self.prefs.value('privacy','Standard Private'))
        rule=QComboBox()
        rule.addItems(['Block third-party cookies','Allow all cookies','Block all cookies'])
        rule.setCurrentIndex(self.prefs.value('rule',0,type=int))
        remember=QCheckBox('Remember logins and site data after closing')
        remember.setChecked(self.prefs.value('remember',False,type=bool))
        allow=QLineEdit(self.prefs.value('cookieSites',''))
        allow.setPlaceholderText('example.org, www.example.org')
        f.addRow('Mode',mode)
        f.addRow('Cookies',rule)
        f.addRow('',remember)
        f.addRow('Allow third parties on',allow)
        f.addRow(QLabel('Custom exceptions apply to exact HTTPS sites. Block all overrides exceptions.\nStandard Private keeps cookies and website storage in memory.\nRemember logins saves site data on disk. Earlier saved profiles are retained.'))
        def preset(name):
            custom=name=='Custom'
            for field in [rule,remember,allow]:field.setEnabled(custom)
            if not custom:
                rule.setCurrentIndex(0)
                remember.setChecked(name=='Remember logins')
        mode.currentTextChanged.connect(preset)
        preset(mode.currentText())
        f.addRow(QLabel('Active profile • '+('Temporary' if self.profile.isOffTheRecord() else 'Saved')+'  |  Cookies by site and name'))
        rows=QListWidget()
        rows.setMaximumHeight(120)
        f.addRow(rows)
        # The cookie signal borrows Qt memory. Keep only immutable identities.
        visible=[]
        def refresh():
            rows.clear()
            visible[:]=sorted(self.cookies)
            for domain,path,name in visible:
                rows.addItem(domain+'   '+name.decode('utf8','replace')+'   '+path)
        def delete_selected():
            from PyQt6.QtNetwork import QNetworkCookie
            index=rows.currentRow()
            if 0<=index<len(visible):
                domain,path,name=visible[index]
                target=QNetworkCookie(name)
                target.setDomain(domain)
                target.setPath(path)
                secure,http=getattr(self.profile,'cookie_attrs',{}).get((domain,path,name),(False,False))
                target.setSecure(secure)
                target.setHttpOnly(http)
                self.jar.deleteCookie(target)
                from PyQt6.QtCore import QTimer
                QTimer.singleShot(250,lambda:refresh() if d.isVisible() else None)
        refresh()
        buttons=QHBoxLayout()
        for text,fn in [('Refresh',refresh),('Delete selected',delete_selected),('Delete all cookies',lambda: self.jar.deleteAllCookies() if QMessageBox.question(d,'Delete cookies','Sign out of sites in the active profile?')==QMessageBox.StandardButton.Yes else None)]:
            b=QPushButton(text)
            b.clicked.connect(fn)
            buttons.addWidget(b)
        f.addRow(buttons)
        ok=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        f.addRow(ok)
        def save():
            hosts=[s.strip().lower() for s in allow.text().split(',') if s.strip()]
            if any(not re.fullmatch(r'[a-z0-9.-]+',s) or not valid('https://'+s) for s in hosts):
                QMessageBox.warning(d,'Site names','Enter hostnames only, separated by commas.')
                return
            for k,v in [('privacy',mode.currentText()),('rule',rule.currentIndex()),('remember',remember.isChecked()),('cookieSites',','.join(hosts))]:
                self.prefs.setValue(k,v)
            if not remember.isChecked():self.prefs.remove('sessionTabs')
            self.prefs.sync()
            self.apply_settings()
            if remember.isChecked()==self.profile.isOffTheRecord():
                QMessageBox.information(d,'Restart required','Close Aevora completely and reopen it before signing in. The storage change takes effect on restart.')
            d.accept()
        ok.accepted.connect(save)
        ok.rejected.connect(d.reject)
        d.exec()

    def home(self):
        url=home_url(self.prefs)
        v=self.view()
        if v is not None:v.setUrl(QUrl(url))
    def open_startup(self,external):
        if external is not None:
            self.new(False,url=external)
            return
        # Private sessions and private tabs never restore saved session data.
        if self.prefs.value('restoreSession',False,type=bool) and self.keep_sites:
            try:saved=json.loads(self.prefs.value('sessionTabs','[]'))
            except (TypeError,ValueError):saved=[]
            urls=[u for u in saved if isinstance(u,str) and valid(u)][:20] if isinstance(saved,list) else []
            if urls:
                for u in urls:self.new(False,url=u)
                self.tabs.setCurrentIndex(0)
                return
        self.new(self.prefs.value('startup',True,type=bool))
    def saved(self):
        return json.loads(self.prefs.value('marks','{}'))
    def star(self):
        url=self.view().url().toString(QUrl.ComponentFormattingOption.FullyEncoded)
        if not valid(url):
            self.statusBar().showMessage('Open an HTTPS page first.',3000)
            return
        marks=self.saved()
        name,ok=QInputDialog.getText(self,'Save bookmark','Name • stored on this device',text=marks.get(url,self.view().title() or url))
        if ok and name.strip():
            marks[url]=name.strip()
            self.prefs.setValue('marks',json.dumps(marks))
            self.prefs.sync()
            self.refresh_shelf()
            self.statusBar().showMessage('Bookmark saved',2500)
    def import_sources(self,paths,automatic=False):
        from importer import merge
        before=self.saved()
        seen=set(json.loads(self.prefs.value('import_seen','[]'))) if automatic else set()
        after,skipped,errors,scanned=merge(paths,before,seen)
        added=len(after)-len(before)
        if added:self.prefs.setValue('marks',json.dumps(after))
        if automatic:self.prefs.setValue('import_seen',json.dumps(sorted(seen|scanned)))
        self.prefs.sync()
        report=f'{added} added  •  {skipped} duplicate, previously seen or unsupported'
        if errors:report+=f' • {len(errors)} unreadable. Close the source browser and retry.'
        if self.prefs.status()!=QSettings.Status.NoError:report='Could not save bookmarks. Check your profile permissions.'
        if added:self.refresh_shelf()
        if automatic:
            if added or errors:self.statusBar().showMessage(report,10000)
        else:QMessageBox.information(self,'Bookmark import',report)
        return scanned
    def auto_import(self):
        from importer import profiles
        selected=set(json.loads(self.prefs.value('import_sources','[]')))
        if selected:
            found=profiles()
            sources=[p for p in found if str(p) in selected]
            if sources:self.import_sources(sources,True)
    def import_dialog(self):
        from importer import profiles
        from PyQt6.QtWidgets import QFileDialog
        from pathlib import Path
        d=QDialog(self)
        d.setWindowTitle('Import bookmarks')
        d.resize(570,410)
        layout=QVBoxLayout(d)
        layout.addWidget(QLabel('Choose profiles to copy bookmarks into Aevora.'))
        items=QListWidget()
        layout.addWidget(items)
        selected=set(json.loads(self.prefs.value('import_sources','[]')))
        rows=[]
        for path,label in profiles().items():
            row=QListWidgetItem(label)
            row.setToolTip(str(path))
            row.setCheckState(Qt.CheckState.Checked if str(path) in selected else Qt.CheckState.Unchecked)
            items.addItem(row)
            rows.append((row,path))
        if not rows:items.addItem('No profiles detected. Use an exported HTML file below.')
        auto=QCheckBox('Import new bookmarks from checked profiles at startup')
        auto.setChecked(bool(selected))
        layout.addWidget(auto)
        layout.addWidget(QLabel('Copies titles and links into one local list. HTTP links become HTTPS.\nExisting bookmarks are kept. Passwords and history stay behind.'))
        def apply():
            paths=[path for row,path in rows if row.checkState()==Qt.CheckState.Checked]
            if not paths and (auto.isChecked() or not selected):
                QMessageBox.information(d,'Import','Select a profile or choose an HTML file.')
                return
            enabled=auto.isChecked()
            self.prefs.setValue('import_sources',json.dumps([str(p) for p in paths] if enabled else []))
            self.prefs.remove('import_seen')
            self.prefs.sync()
            d.accept()
            if paths:
                scanned=self.import_sources(paths,False)
                if enabled:
                    self.prefs.setValue('import_seen',json.dumps(sorted(scanned)))
                    self.prefs.sync()
        def html():
            name,_=QFileDialog.getOpenFileName(d,'Import exported bookmarks','','Bookmarks (*.html *.htm)')
            if name:
                d.accept()
                self.import_sources([Path(name)])
        buttons=QHBoxLayout()
        layout.addLayout(buttons)
        for label,fn in [('HTML file…',html),('Import selected',apply),('Cancel',d.reject)]:
            b=QPushButton(label)
            b.clicked.connect(fn)
            buttons.addWidget(b)
        if selected:
            stop=QPushButton('Stop automatic imports')
            def disable():
                self.prefs.remove('import_sources')
                self.prefs.remove('import_seen')
                self.prefs.sync()
                d.accept()
            stop.clicked.connect(disable)
            layout.addWidget(stop)
        d.exec()
    def default_browser(self):
        try:
            uri='ms-settings:defaultapps'
            if sys.getwindowsversion().build>=22000:uri+='?registeredAppUser=Aegis'
            os.startfile(uri)
        except OSError:
            QMessageBox.information(self,'Default browser','Open Windows Settings → Apps → Default apps. Select Aevora for HTTP and HTTPS.')
    def about(self):
        from PyQt6.QtWidgets import QTextBrowser
        from pathlib import Path
        d=QDialog(self)
        d.setWindowTitle('About Aevora')
        d.resize(490,440)
        layout=QVBoxLayout(d)
        layout.setContentsMargins(26,24,26,22)
        logo=QLabel()
        logo.setPixmap(self.windowIcon().pixmap(80,80))
        layout.addWidget(logo,0,Qt.AlignmentFlag.AlignCenter)
        for text,size,color in [('Aevora Browser',26,'#ffffff'),('A New Era of Privacy',15,'#67e2c5'),('1.0.0 RC16',13,'#67e2c5'),
                                ('Created by Randall Coulter',18,'#ffffff'),('© 2026 Randall Coulter',14,'#b8cdd5')]:
            line=QLabel(text)
            line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line.setStyleSheet(f'color:{color};font-size:{size}px;padding:3px')
            layout.addWidget(line)
        info=QLabel('Aevora uses Qt WebEngine and EasyList and EasyPrivacy filters.\nThe application source is licensed under GNU GPL v3.')
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        info.setStyleSheet('color:#c6d5df;font:13px sans-serif;padding:10px')
        layout.addWidget(info)
        def licenses():
            dialog=QDialog(d)
            dialog.setWindowTitle('Copyright and licenses')
            dialog.resize(650,550)
            box=QVBoxLayout(dialog)
            body=QTextBrowser()
            body.setStyleSheet('background:#142832;color:#e0f3f3;padding:12px')
            body.setPlainText('\n\n'.join((Path(__file__).parent/name).read_text(encoding='utf8') for name in ['COPYRIGHT.txt','NOTICE.txt','GPL.txt']))
            box.addWidget(body)
            dialog.exec()
        for label,action in [('Copyright and licenses',licenses),('Close',d.accept)]:
            b=QPushButton(label)
            b.clicked.connect(action)
            layout.addWidget(b)
        d.exec()
    def login_actions(self):
        from PyQt6.QtCore import QTimer
        from pathlib import Path
        from passwords import origin,manage
        self.prompt=QToolBar('Logins',self)
        self.prompt.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.BottomToolBarArea,self.prompt)
        self.prompt.hide()
        title=QLabel()
        self.prompt.addWidget(title)
        self.dismissed_login=None
        self.login_epoch=0
        def act(mode):
            v=self.view()
            if v and self.login_site==origin(v.url()):
                manage(self,mode)
        for label,mode in [('Autofill','fill'),('Save login…','save')]:
            b=QPushButton(label.replace('&','&&'))
            b.clicked.connect(lambda checked=False,m=mode:act(m))
            self.prompt.addWidget(b)
        close=QPushButton('Dismiss')
        def dismiss():
            self.dismissed_login=(self.view(),self.view().url().toString())
            self.prompt.hide()
        close.clicked.connect(dismiss)
        self.prompt.addWidget(close)
        script=Path(__file__).with_name('fill.js').read_text()
        self.login_site=''
        self._login_probe_key=None
        self._login_probe_at=0.0
        import time
        def probe():
            v=self.view()
            if not v or not self.isActiveWindow() or QApplication.activeModalWidget():return
            site=origin(v.url())
            if not site or self.dismissed_login==(v,v.url().toString()) or not self.prefs.value('loginPrompts',True,type=bool):
                self.prompt.hide()
                return
            # Avoid running the form probe more than once every 4 seconds
            # while the same page stays active. URL changes probe immediately.
            now=time.monotonic()
            key=(v,v.url().toString())
            if key==self._login_probe_key and now-self._login_probe_at<4.0:return
            self._login_probe_key=key
            self._login_probe_at=now
            epoch=self.login_epoch
            def found(ok):
                from PyQt6 import sip
                if sip.isdeleted(self) or sip.isdeleted(v) or epoch!=self.login_epoch or v!=self.view():return
                self.login_site=site
                title.setText('   '+site+'   ')
                self.prompt.setVisible(ok is True and site==origin(v.url()))
            v.page().runJavaScript('('+script+')('+json.dumps(site)+',null,null,"probe")',1,found)
        self.login_timer=QTimer(self)
        self.login_timer.timeout.connect(probe)
        self.login_timer.start(1200)
        self.probe_login=probe

    def backup_dialog(self,export):
        from PyQt6.QtWidgets import QInputDialog,QFileDialog
        from PyQt6.QtCore import QUrl
        import backup
        if export:
            password,ok=QInputDialog.getText(self,'Encrypted backup','Choose a passphrase for the backup (at least 12 characters). There is no recovery.',QLineEdit.EchoMode.Password)
            if not ok:return
            if len(password)<12:
                QMessageBox.warning(self,'Encrypted backup','Use at least 12 characters.')
                return
            name,_=QFileDialog.getSaveFileName(self,'Save encrypted backup','aevora-backup.aeb','Aevora backup (*.aeb)')
            if not name:return
            if not name.lower().endswith('.aeb'):name+='.aeb'
            try:
                raw=backup.encrypt_backup(backup.export_data(self.prefs),password)
                Path(name).write_bytes(raw)
            except (OSError,ValueError) as exc:
                QMessageBox.warning(self,'Encrypted backup','Could not save the backup: '+str(exc)[:160])
                return
            count=len(backup.export_data(self.prefs)['bookmarks'])
            QMessageBox.information(self,'Encrypted backup','Saved '+str(count)+' bookmarks and settings to:\n'+name+'\n\nKeep the passphrase safe. It cannot be recovered.')
        else:
            name=QFileDialog.getOpenFileName(self,'Open encrypted backup','','Aevora backup (*.aeb)')[0]
            if not name:return
            password,ok=QInputDialog.getText(self,'Restore backup','Enter the backup passphrase.',QLineEdit.EchoMode.Password)
            if not ok:return
            try:
                data=backup.decrypt_backup(Path(name).read_bytes(),password)
                marks,keys=backup.restore(self.prefs,data)
            except Exception:
                QMessageBox.warning(self,'Restore backup','Could not restore: wrong passphrase or damaged file.')
                return
            self.apply_settings()
            QMessageBox.information(self,'Restore backup','Restored '+str(marks)+' new bookmarks and '+str(keys)+' settings. Existing bookmarks were kept.')

    def print_current(self,view=None):
        from printing import print_page
        target=view or self.view()
        if target is not None:
            print_page(self,target)
    def passwords(self):
        from passwords import manage
        manage(self)

    def changeEvent(self,event):
        from PyQt6.QtCore import QEvent
        super().changeEvent(event)
        if event.type()==QEvent.Type.WindowStateChange and hasattr(self,'exit_full'):
            self.exit_full.setVisible(self.isFullScreen())
            self.refresh_status()

    def show_startup(self):
        mode=self.prefs.value('startupWindow','Maximized')
        if mode=='Windowed':self.showNormal()
        elif mode=='Maximized':self.showMaximized()
        else:
            self.showFullScreen()
            self.statusBar().showMessage('Press F11 to leave full screen',5000)

    def toggle_fullscreen(self):
        if getattr(self,"video_view",None):self.escape();return
        if self.isFullScreen():
            if self.restore_maximized:self.showMaximized()
            else:self.showNormal()
        else:
            self.restore_maximized=self.isMaximized()
            self.showFullScreen()

    def uninstall_appimage(self):
        from pathlib import Path
        from PyQt6.QtCore import QFile
        import shlex
        target=Path(os.environ.get('APPIMAGE',''))
        if not (target.is_absolute() and target.is_file() and target.name.lower().startswith(('aegis','aevora')) and target.suffix.lower()=='.appimage'):
            QMessageBox.information(self,'Uninstall Aevora','Open the Aevora AppImage directly to use this option.')
            return
        paths=[target]
        share=Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')
        shortcut=share/'applications/aegis.desktop'
        if shortcut.is_file() and not shortcut.is_symlink():
            try:
                cmd=next(line[5:] for line in shortcut.read_text().splitlines() if line.startswith('Exec=')).strip()
                # Parse the executable path without POSIX shell rules so a
                # Windows-style path with backslashes is not mangled on any host.
                exe=cmd[1:].split('"',1)[0] if cmd.startswith('"') else cmd.split(' ',1)[0]
                if Path(exe)==target:
                    paths.append(shortcut)
                    icon=share/'icons/aegis-browser.png'
                    if icon.is_file() and not icon.is_symlink() and icon.read_bytes()==Path(__file__).with_name('aegis.png').read_bytes():paths.append(icon)
            except (StopIteration,IndexError,ValueError,OSError):pass
        box=QMessageBox(self)
        box.setWindowTitle('Uninstall Aevora')
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText('Close Aevora and move these files to Trash?\n\n'+'\n'.join(map(str,paths))+'\n\nBookmarks, settings, cookies and the password vault will remain on this computer.')
        box.setStandardButtons(QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec()!=QMessageBox.StandardButton.Yes:return
        for path in paths:
            if not QFile.moveToTrash(str(path))[0]:
                QMessageBox.warning(self,'Uninstall Aevora','Could not move this file to Trash. Check permissions.\n'+str(path))
                if path==target:return
        QApplication.closeAllWindows()

    def settings_dialog(self):
        d=QDialog(self)
        d.setWindowTitle('Aevora settings')
        from PyQt6.QtWidgets import QScrollArea,QWidget,QFrame,QLayout
        from PyQt6.QtCore import QTimer
        class ZoomBox(QSpinBox):
            def wheelEvent(self,event):
                event.ignore()  # Scroll through settings without changing page zoom.
        area=self.screen().availableGeometry()
        d.resize(min(810,int(area.width()*.94)),min(740,int(area.height()*.86)))
        d.setSizeGripEnabled(True)
        layout=QVBoxLayout(d)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        scroll.setStyleSheet("""
            QScrollArea, QWidget#settingsBody {background:#101d26}
            QScrollBar:vertical {background:#142530;width:14px;margin:0}
            QScrollBar::handle:vertical {background:#5dacaa;min-height:34px;border-radius:5px}
            QScrollBar::handle:vertical:hover {background:#67e2c5}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
            QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
        """)
        body=QWidget()
        body.setObjectName('settingsBody')
        form=QFormLayout(body)
        form.setContentsMargins(4,4,12,8)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        rail=QListWidget()
        rail.setFixedWidth(136)
        sections=QHBoxLayout()
        sections.addWidget(rail)
        sections.addWidget(scroll,1)
        layout.addLayout(sections,1)
        anchors=[]
        def section(text):
            l=QLabel(text.upper())
            l.setStyleSheet('font-weight:bold;padding-top:12px;border-bottom:1px solid #54747c')
            anchors.append(l);rail.addItem(text);form.addRow(l)
        rail.currentRowChanged.connect(lambda i:scroll.verticalScrollBar().setValue(anchors[i].y()) if i>=0 else None)
        section('Sync')
        home=QLineEdit(home_url(self.prefs))
        pair=QPushButton('Local sync • Pair devices')
        pair.clicked.connect(lambda:(d.reject(),self.pair_dialog()))
        form.addRow(pair)
        cloud=QPushButton('Server account and sync…')
        cloud.setEnabled(not self.prefs.value('localRole',''))
        cloud.clicked.connect(lambda:(d.reject(),self.cloud_dialog()))
        form.addRow(cloud)
        section('General')
        form.addRow('Homepage',home)
        reset=QPushButton('Restore DuckDuckGo')
        reset.clicked.connect(lambda:home.setText(HOME))
        form.addRow('',reset)
        zoom=ZoomBox()
        zoom.setRange(50,200)
        zoom.setSingleStep(10)
        zoom.setSuffix('%')
        zoom.setValue(self.prefs.value('zoom',100,type=int))
        from PyQt6.QtWidgets import QComboBox
        class StartupBox(QComboBox):
            def wheelEvent(self,event):event.ignore()
        startup_window=StartupBox()
        startup_window.setObjectName('startupWindow')
        startup_window.addItems(['Full screen','Maximized','Windowed'])
        startup_window.setCurrentText(self.prefs.value('startupWindow','Maximized'))
        form.addRow('Open Aevora in',startup_window)
        form.addRow(QLabel('Applies on next launch. Press F11 to toggle full screen.'))
        form.addRow('Page zoom',zoom)
        theme=StartupBox();theme.addItems(['Dark','Light','System'])
        theme.setCurrentText(self.prefs.value('theme','Dark'))
        form.addRow('Theme',theme)
        boxes={}
        for key,title in [('startup','Open homepage at startup'),('newtab','Open homepage in new tabs'),('ads','Block ads and trackers'),('ytfilter','Block YouTube video ads (beta)'),('js','Allow JavaScript'),('images','Load images'),('loginPrompts','Show autofill and save prompts')]:
            boxes[key]=QCheckBox(title)
            boxes[key].setChecked(self.prefs.value(key,True,type=bool))
            form.addRow('',boxes[key])
        js_warning=QLabel('JavaScript is off. Many websites will stop working correctly: sign-in, search, video, maps and forms may fail or show a blank page. Turn "Allow JavaScript" back on for normal browsing.')
        js_warning.setWordWrap(True)
        js_warning.setStyleSheet('color:#e6a439;font:bold 13px sans-serif')
        js_warning.setVisible(not boxes['js'].isChecked())
        boxes['js'].toggled.connect(lambda on:js_warning.setVisible(not on))
        form.addRow('',js_warning)
        section('Tabs & toolbar')
        def option(key,title,default):
            b=QCheckBox(title);b.setChecked(self.prefs.value(key,default,type=bool))
            boxes[key]=b;form.addRow('',b)
        option('restoreSession','Restore previous saved-session tabs at startup instead of the homepage (private tabs are never saved)',False)
        option('suggest','Address suggestions from bookmarks only',True)
        option('sleepTabs','Freeze eligible background tabs after 15 minutes',True)
        option('memSaver','Discard inactive background tabs after 30 minutes to save memory (reloads when selected)',True)
        for label in ('Home','Video','Downloads'):option('show'+label,'Show '+label,True)
        section('Privacy')
        exceptions=QPushButton('Manage saved Shield rules…')
        exceptions.clicked.connect(self.exceptions_dialog)
        form.addRow('',exceptions)
        option('consentHide','Hide common cookie consent banners (cosmetic only; does not change consent or cookies)',True)
        option('clean','Remove tracking tags from typed and pasted URLs',True)
        option('rtc','Restrict WebRTC to public interfaces',True)
        option('noGL','Disable WebGL to reduce fingerprinting',False)
        option('refreshFilters','Refresh EasyList and EasyPrivacy weekly on launch',True)
        update=QPushButton('Update ad filters now')
        update.clicked.connect(lambda:(d.reject(),self.refresh_filters()))
        form.addRow('',update)
        backup_row=QHBoxLayout()
        b_export=QPushButton('Back up settings and bookmarks…')
        b_export.setAutoDefault(False)
        b_export.clicked.connect(lambda:(d.reject(),self.backup_dialog(True)))
        b_restore=QPushButton('Restore backup…')
        b_restore.setAutoDefault(False)
        b_restore.clicked.connect(lambda:(d.reject(),self.backup_dialog(False)))
        backup_row.addWidget(b_export);backup_row.addWidget(b_restore)
        form.addRow(backup_row)
        form.addRow(QLabel('Backups are encrypted with your passphrase. They include bookmarks and\nprivacy settings only. Passwords, cookies and sync keys stay out.'))
        logins=QPushButton('Passwords…   Ctrl+Shift+L')
        logins.clicked.connect(lambda:(d.reject(),self.passwords()))
        form.addRow('',logins)
        saved=QPushButton('Trusted site • remember this site…')
        saved.clicked.connect(lambda:(d.reject(),self.open_trusted()))
        form.addRow('',saved)
        privacy=QPushButton('Privacy && cookies…')
        privacy.clicked.connect(self.privacy)
        form.addRow('',privacy)
        boxes['aiCompat']=QCheckBox('ChatGPT and Claude compatibility')
        boxes['aiCompat'].setChecked(self.prefs.value('aiCompat',False,type=bool))
        form.addRow('',boxes['aiCompat'])
        form.addRow(QLabel('Allows sign-in cookies and canvas access on AI sites and Google sign-in tabs.\nFor up to 5 minutes, Google Accounts pages may also load Google analytics requests.'))
        boxes['ytlogin']=QCheckBox('YouTube sign-in compatibility')
        boxes['ytlogin'].setChecked(self.prefs.value('ytlogin',False,type=bool))
        form.addRow('',boxes['ytlogin'])
        form.addRow(QLabel('Allows cookie access between YouTube and Google Accounts.\nYouTube ad filtering is controlled separately.'))
        protection=StartupBox()
        protection.setObjectName('protection')
        protection.addItems(['Custom']+list(PROTECTION_PRESETS))
        saved_protection=self.prefs.value('protection','Custom')
        protection.setCurrentText(saved_protection if saved_protection in ['Custom']+list(PROTECTION_PRESETS) else 'Custom')
        form.addRow('Protection level',protection)
        form.addRow(QLabel('Balanced: ads, YouTube filter, weekly filter refresh, tracking cleanup and WebRTC limits.\nStrict: adds WebGL off and no address suggestions.\nMaximum: adds JavaScript off and hides login prompts. Many sites will not work with JavaScript off.'))
        def choose_protection(name):
            values=PROTECTION_PRESETS.get(name)
            if values:
                for key,value in values.items():
                    if key in boxes:boxes[key].setChecked(value)
        protection.currentTextChanged.connect(choose_protection)
        section('Download Shield')
        boxes['shieldEnabled']=QCheckBox('Scan browser downloads and completed torrents before opening')
        boxes['shieldEnabled'].setChecked(self.prefs.value('shieldEnabled',True,type=bool))
        form.addRow('',boxes['shieldEnabled'])
        boxes['shieldAutoUpdate']=QCheckBox('Update malware signatures automatically (system ClamAV or Windows Defender)')
        boxes['shieldAutoUpdate'].setChecked(self.prefs.value('shieldAutoUpdate',True,type=bool))
        form.addRow('',boxes['shieldAutoUpdate'])
        form.addRow(QLabel('Files are staged in a private folder and scanned locally before release. Files and hashes stay on this device.\nLinux uses ClamAV; Windows uses Microsoft Defender. Quarantined files stay held until you rescan, restore or delete them.'))
        try:
            auto='automatic updates: on' if self.transfers.shield.auto_update_enabled() else 'automatic updates: off'
            shield_status_text='Scanner: '+self.transfers.shield.signature_summary()+' • '+auto
        except Exception:
            shield_status_text='Scanner: status unavailable'
        shield_status_label=QLabel(shield_status_text)
        shield_status_label.setWordWrap(True)
        form.addRow(shield_status_label)
        shield_buttons=QHBoxLayout()
        shield_manager=QPushButton('Download Shield manager…')
        shield_manager.setAutoDefault(False)
        shield_manager.clicked.connect(lambda:(d.reject(),self.transfers.open_shield_manager()))
        shield_update=QPushButton('Update malware signatures now')
        shield_update.setAutoDefault(False)
        shield_update.clicked.connect(lambda:(d.reject(),self.transfers.update_signatures()))
        shield_buttons.addWidget(shield_manager)
        shield_buttons.addWidget(shield_update)
        try:
            if self.transfers.shield.clamav_install_info().get('supported'):
                shield_install=QPushButton('Install ClamAV…')
                shield_install.setAutoDefault(False)
                shield_install.clicked.connect(lambda:(d.reject(),self.transfers.install_clamav()))
                shield_buttons.addWidget(shield_install)
        except Exception:
            pass
        form.addRow(shield_buttons)
        form.addRow(QLabel('Sync is optional. Local copies remain after sign-out.\nReload open pages for content changes.'))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        section('Browser')
        imp=QPushButton('Import bookmarks…')
        imp.clicked.connect(self.import_dialog)
        form.addRow('',imp)
        if sys.platform.startswith('linux'):
            default=QPushButton('Make Aevora my default browser…')
            default.clicked.connect(self.linux_default)
            form.addRow('',default)
        if os.name=='nt':
            default=QPushButton('Make Aevora my default browser…')
            default.clicked.connect(self.default_browser)
            form.addRow('',default)
            form.addRow('',QLabel('Choose Aevora for HTTP and HTTPS in Windows.'))
        import release_check
        checks=QCheckBox('Notify me of stable releases via GitHub' if len(release_check.CHANNEL)==1 else 'Automatically download verified browser updates')
        checks.setChecked(bool(release_check.CHANNEL) and self.prefs.value('autoRelease',True,type=bool))
        checks.setEnabled(bool(release_check.CHANNEL))
        checks.toggled.connect(lambda enabled:self.prefs.setValue('autoRelease',enabled))
        form.addRow('',checks)
        btn=QPushButton('Check for browser updates…')
        btn.clicked.connect(lambda:release_check.start(self,True))
        form.addRow('',btn)
        about=QPushButton('About Aevora')
        about.clicked.connect(self.about)
        if sys.platform.startswith('linux') and os.environ.get('APPIMAGE'):
            remove_app=QPushButton('Uninstall Aevora…')
            remove_app.setAutoDefault(False)
            remove_app.clicked.connect(lambda:(d.reject(),self.uninstall_appimage()))
            form.addRow('',remove_app)
        form.addRow('',about)
        for note in body.findChildren(QLabel):
            if len(note.text())>35:note.setWordWrap(True)
        if self.prefs.value("theme","Dark")=="Light":scroll.setStyleSheet("QScrollArea,QWidget#settingsBody {background:#edf3f6}")
        scroll.setWidget(body)
        layout.addWidget(buttons)
        def fit():
            available=d.screen().availableGeometry()
            frame=d.frameGeometry()
            extra=max(0,frame.height()-d.height())
            if frame.height()>available.height():
                d.resize(d.width(),max(1,available.height()-extra-12))
            frame=d.frameGeometry()
            frame.moveCenter(self.frameGeometry().center())
            d.move(max(available.left(),min(frame.left(),available.right()-frame.width()+1)),
                   max(available.top(),min(frame.top(),available.bottom()-frame.height()+1)))
        QTimer.singleShot(0,fit)
        def save():
            url=home.text().strip()
            if not valid(url):
                scroll.ensureWidgetVisible(home)
                home.setFocus()
                QMessageBox.warning(d,'Homepage','Enter an HTTPS address without login details.')
                return
            changed_ai=boxes['aiCompat'].isChecked()!=self.guard.ai
            self.prefs.setValue('theme',theme.currentText())
            self.prefs.setValue('home',url)
            self.prefs.setValue('startupWindow',startup_window.currentText())
            self.prefs.setValue('zoom',zoom.value())
            for k,b in boxes.items():self.prefs.setValue(k,b.isChecked())
            if not boxes['restoreSession'].isChecked() or not self.prefs.value('remember',False,type=bool):self.prefs.remove('sessionTabs')
            chosen=protection.currentText()
            if chosen in PROTECTION_PRESETS and all(boxes[k].isChecked()==v for k,v in PROTECTION_PRESETS[chosen].items()):
                self.prefs.setValue('protection',chosen)
            else:
                self.prefs.setValue('protection','Custom')
            self.prefs.sync()
            self.apply_settings()
            d.accept()
            if changed_ai and self.view() and ai_site(self.view().url()):
                self.view().page().triggerAction(QWebEnginePage.WebAction.ReloadAndBypassCache)
        buttons.accepted.connect(save)
        buttons.rejected.connect(d.reject)
        d.exec()
    def mount_scriptlet_script(self):
        from PyQt6.QtWebEngineCore import QWebEngineScript
        from pathlib import Path
        scripts=self.profile.scripts()
        if hasattr(self,'scriptlet_script'):
            scripts.remove(self.scriptlet_script)
            del self.scriptlet_script
        rules=getattr(self.guard,'scriptlet_rules',None)
        if not (self.guard.enabled and self.prefs.value('ads',True,type=bool) and rules):return
        try:
            source=Path(__file__).with_name('scriptlets.js').read_text(encoding='utf8')
            source+='\nAevoraScriptlets('+json.dumps(rules,ensure_ascii=False,separators=(',',':'))+');\n'
        except Exception:return
        script=QWebEngineScript()
        script.setName('Aevora scriptlet filter')
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(True)
        script.setSourceCode(source)
        scripts.insert(script)
        self.scriptlet_script=script
    def apply_settings(self):
        self.appearance()
        self.guard.exceptions=hosts(self.prefs,'unshield')
        denied=hosts(self.prefs,'denyCookies')
        allowed=hosts(self.prefs,'allowCookies')
        self.guard.enabled=self.prefs.value('ads',True,type=bool)
        self.guard.ai=self.prefs.value('aiCompat',False,type=bool)
        ai=self.guard.ai
        compat=self.prefs.value('ytlogin',False,type=bool)
        rule=self.prefs.value('rule',0,type=int)
        sites=frozenset(self.prefs.value('cookieSites','').split(','))-{''} if self.prefs.value('privacy','Standard Private')=='Custom' else frozenset()
        def policy(req):
            host=req.firstPartyUrl.host() if req.firstPartyUrl.scheme()=='https' and req.firstPartyUrl.port(443)==443 else ''
            if rule==2 or host in denied:return False
            if host in allowed:return True
            if req.thirdParty and verification_cookie(req):return True
            if rule==1 or cookie_allowed(req,compat) or auth_cookie(req):return True
            if ai and google_identity(req.firstPartyUrl) and google_identity(req.origin):return True
            if ai and ai_site(req.firstPartyUrl) and google_identity(req.origin):
                return True
            if ai and ai_resource(req.firstPartyUrl,req.origin) and req.origin.host() in ('challenges.cloudflare.com','auth.openai.com','auth0.openai.com','auth.chatgpt.com'):
                return True
            return req.firstPartyUrl.scheme()=='https' and req.firstPartyUrl.host() in sites
        self.cookie_policy=policy
        self.jar.setCookieFilter(policy)
        for saved in self.remembered.values():
            saved.cookieStore().setCookieFilter(trust_policy(saved.trusted,rule,denied))
        self.profile.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled,True)
        attr=QWebEngineSettings.WebAttribute
        for a in (attr.PdfViewerEnabled,attr.PluginsEnabled,attr.FullScreenSupportEnabled):self.profile.settings().setAttribute(a,True)
        self.profile.settings().setAttribute(attr.WebGLEnabled,not self.prefs.value('noGL',False,type=bool))
        self.profile.settings().setAttribute(attr.WebRTCPublicInterfacesOnly,self.prefs.value('rtc',True,type=bool))
        self.guard.youtube=self.prefs.value('ytfilter',True,type=bool)
        from PyQt6.QtWebEngineCore import QWebEngineScript
        from pathlib import Path
        scripts=self.profile.scripts()
        if hasattr(self,'video_script'):scripts.remove(self.video_script)
        if self.guard.enabled and self.guard.youtube:
            script=QWebEngineScript()
            script.setName('Aevora YouTube filter')
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(True)
            script.setSourceCode(Path(__file__).with_name('youtube.js').read_text(encoding='utf8'))
            scripts.insert(script)
            self.video_script=script
        elif hasattr(self,'video_script'):del self.video_script
        if hasattr(self,'consent_script'):scripts.remove(self.consent_script)
        if self.prefs.value('consentHide',True,type=bool):
            script=QWebEngineScript()
            script.setName('Aevora consent banner filter')
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(False)
            script.setSourceCode(Path(__file__).with_name('consent.js').read_text(encoding='utf8'))
            scripts.insert(script)
            self.consent_script=script
        elif hasattr(self,'consent_script'):del self.consent_script
        self.mount_scriptlet_script()
        attr=QWebEngineSettings.WebAttribute
        for key,flag in [('js',attr.JavascriptEnabled),('images',attr.AutoLoadImages)]:
            self.profile.settings().setAttribute(flag,self.prefs.value(key,True,type=bool))
        for saved in self.remembered.values():self.sync_trusted(saved)
        self.zoom=self.prefs.value('zoom',100,type=int)/100
        for i in range(self.tabs.count()):
            v=self.tabs.widget(i)
            v.setZoomFactor(self.zoom)
            self.site_settings(v,v.url())
        self.bump(0)
    def refresh_status(self,*_):
        status=self.statusBar()
        status.setVisible(bool(status.currentMessage()) or not self.exit_full.isHidden() or not self.check_login.isHidden())

    def bump(self,amount=1):
        self.count+=amount
        if not self.guard.enabled:
            self.badge.setText('Filters off')
            self.badge.setAccessibleDescription('Filters off')
            return
        self.badge.setText(str(self.count))
        self.badge.setAccessibleDescription(f'{self.count} blocked this session')
    def view(self):
        return self.tabs.currentWidget()
    def focus_address(self):
        self.address.setFocus()
        self.address.selectAll()
    def site_settings(self,v,url):
        page=v.page()
        auth=getattr(page,'auth_popup',False)
        page.vendor_access=vendor_site(url) or (getattr(page,'vendor_child',False) and (blank_page(url) or vendor_blob(url)))
        verify_current=bool(url.scheme()=='https' and url.port(443)==443 and not url.userInfo() and
                           (url.host() in hosts(self.prefs,'verifySites') or verification_origin(url) or verification_path(url)))
        v.settings().setAttribute(QWebEngineSettings.WebAttribute.ReadingFromCanvasEnabled,
                                  bool(verify_current or (login_page(url) and url.host()=='github.com') or workspace_document(url) or gmail_preview(url) or page.vendor_access or (self.guard.ai and (ai_site(url) or (auth and google_identity(url))))))

    def sign_report(self):
        v=self.view()
        if not v or not getattr(v.page(),'auth_popup',False):return
        page=v.page()
        rule=self.prefs.value('rule',0,type=int)
        report=['Compatibility '+('on' if self.guard.ai else 'off'),
            'Cookies '+('blocked' if rule==2 else 'allowed' if rule==1 else 'site rules'),
            'Google page '+('yes' if google_identity(v.url()) else 'no'),
            'Script errors '+str(page.sign_errors),
            'Google page requests blocked since opening '+str(getattr(self.guard,'consent_blocks',0)-page.block_start)]
        report.extend(page.steps)
        opener=page.opener_ref()
        opener_live=opener is not None and any(self.tabs.widget(i) is opener for i in range(self.tabs.count()))
        if opener_live:
            report.append('Original tab • '+getattr(opener,'last_load','Unknown'))
        profile=page.profile()
        report.append('Popup profile '+('Trusted' if hasattr(page,'trusted') else 'Saved session' if not profile.isOffTheRecord() else 'Private'))
        report.append('Popup request '+getattr(page,'google_flow','Other'))
        events=getattr(profile,'auth_events',())
        now=time.monotonic()
        recent=[e for e in events if now-e[1]<=600]
        report.append('Claude sign-in cookie events added %d, removed %d' % (
            sum(1 for kind,_ in recent if kind=='added'),
            sum(1 for kind,_ in recent if kind=='removed')))
        try:
            from types import SimpleNamespace
            claude_ok=self.cookie_policy(SimpleNamespace(thirdParty=False,firstPartyUrl=QUrl('https://claude.ai/login'),origin=QUrl('https://claude.ai/login')))
        except Exception:
            claude_ok=True
        report.append('Claude cookies '+('allowed' if claude_ok else 'denied'))
        trace=list(getattr(page,'nav_trace',[]))[-6:]
        report.extend('Trace • '+line for line in trace)
        report.extend(f'{key} {n}' for key,n in page.errors_by_type.items())
        report.extend(f'{key} {n}' for key,n in (self.guard.google_counts.copy()-page.start_counts).items())
        if rule==2:report.append('Block all cookies prevents login.')
        if not self.guard.ai:report.append('Enable ChatGPT and Claude compatibility in Settings and start again.')
        if hasattr(page,'trusted'):
            report.append('Trusted hosts '+', '.join(sorted(getattr(page,'trusted',()))))
        if trace and 'claude.ai/login/popup-google-auth' in trace[-1] and 'Stopped or replaced' in trace[-1]:
            report.append('Claude callback stopped before loading. Start again from the original Claude tab.')
        from PyQt6.QtCore import QTimer
        from PyQt6 import sip
        shown=[]
        state={'opener':None,'cookie':None}
        cookie_query=opener_live and opener.page().url().host() in CLAUDE_HOSTS
        def display():
            if state['opener'] is None or (cookie_query and state['cookie'] is None):return
            if shown or sip.isdeleted(self) or sip.isdeleted(v) or v!=self.view():return
            shown.append(True)
            if cookie_query:
                report.append('Claude sign-in cookie '+(state['cookie'] if state['cookie'] in ('present','missing') else 'unknown'))
            report.append('Page '+(state['opener'] if state['opener'] in ('opener connected','opener missing') else 'unresponsive'))
            box=QMessageBox(self)
            box.setWindowTitle('Sign-in check')
            box.setText('\n'.join(report))
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            if cookie_query:
                reset_box=box.addButton('Reset Claude sign-in',QMessageBox.ButtonRole.ActionRole)
                reset_box.clicked.connect(lambda:self.reset_claude_signin(v,opener if opener_live else None))
            box.open()
        def got_opener(value=None):
            state['opener']=value if value in ('opener connected','opener missing') else 'unresponsive'
            display()
        def got_cookie(value=None):
            state['cookie']=value if value in ('present','missing') else 'unknown'
            display()
        def timeout(*_):
            if state['opener'] is None:state['opener']='unresponsive'
            if cookie_query and state['cookie'] is None:state['cookie']='unknown'
            display()
        QTimer.singleShot(2500,timeout)
        page.runJavaScript("window.opener && !window.opener.closed ? 'opener connected' : 'opener missing'",1,got_opener)
        if cookie_query:
            opener.page().runJavaScript("(()=>{try{return document.cookie.split('; ').some(c=>c.startsWith('__Host-google-start='))?'present':'missing'}catch(e){return 'unknown'}})()",1,got_cookie)

    def reset_claude_auth(self,profile=None,views=()):
        """Clear only Claude sign-in cookies and Claude site storage."""
        profile=profile or self.profile
        from PyQt6.QtNetwork import QNetworkCookie
        count=0
        attrs=getattr(profile,'cookie_attrs',{})
        for domain,path,name in sorted(getattr(profile,'cookie_identities',())):
            if not claude_cookie_domain(domain):continue
            cookie=QNetworkCookie(name)
            cookie.setDomain(domain)
            cookie.setPath(path)
            secure,http=attrs.get((domain,path,name),(False,False))
            cookie.setSecure(secure)
            cookie.setHttpOnly(http)
            profile.cookieStore().deleteCookie(cookie)
            count+=1
        clear=("(()=>{try{localStorage.clear();sessionStorage.clear();"
               "if(window.caches&&caches.keys)caches.keys().then(k=>k.forEach(x=>caches.delete(x))).catch(()=>{});"
               "if(navigator.serviceWorker&&navigator.serviceWorker.getRegistrations)navigator.serviceWorker.getRegistrations().then(r=>r.forEach(x=>x.unregister())).catch(()=>{});"
               "if(indexedDB.databases)indexedDB.databases().then(d=>d.forEach(x=>{try{indexedDB.deleteDatabase(x.name)}catch(e){}})).catch(()=>{})}catch(e){}})()")
        for view in views:
            if view is not None and view.url().host() in CLAUDE_HOSTS:
                view.page().runJavaScript(clear)
        return count

    def reset_claude_signin(self,popup,opener):
        from PyQt6.QtCore import QUrl
        profile=popup.page().profile()
        views=[self.tabs.widget(i) for i in range(self.tabs.count())]
        self.reset_claude_auth(profile,views)
        if opener is not None and any(self.tabs.widget(i) is opener for i in range(self.tabs.count())):
            self.close_signin(popup,opener)
            opener.setUrl(QUrl('https://claude.ai/login'))
        else:
            index=self.tabs.indexOf(popup)
            if index>=0:self.remove(index)
        self.statusBar().showMessage('Claude sign-in data cleared in this profile. Other sites stay signed in. Start Google sign-in again.',10000)

    def sync_trusted(self,profile):
        for flag in QWebEngineSettings.WebAttribute:
            profile.settings().setAttribute(flag,self.profile.settings().testAttribute(flag))
        profile.scripts().clear()
        if hasattr(self,'video_script'):profile.scripts().insert(self.video_script)
        if hasattr(self,'consent_script'):profile.scripts().insert(self.consent_script)

    def open_trusted(self):
        import hashlib
        from PyQt6.QtWidgets import QMessageBox
        v=self.view()
        if not v:return
        url=v.url()
        host=url.host()
        if not host or not trusted_origin(url,{host}):
            QMessageBox.information(self,'Trusted site','Visit an HTTPS site first.')
            return
        if hasattr(v.page(),'trusted'):
            if QMessageBox.question(self,'Clear saved cookies','Clear all cookies in this trusted profile? Local website storage remains. Close its tabs after clearing.')==QMessageBox.StandardButton.Yes:
                v.page().profile().cookieStore().deleteAllCookies()
            return
        rule=self.prefs.value('rule',0,type=int)
        denied=hosts(self.prefs,'denyCookies')
        if rule==2 or host in denied:
            QMessageBox.information(self,'Trusted site','Your cookie policy blocks this site.')
            return
        sites=frozenset([host])
        if host in ('claude.ai','www.claude.ai','claude.com','www.claude.com','sso.claude.com','platform.claude.com') and self.guard.ai:
            sites=CLAUDE_TRUSTED
        if host in ('www.youtube.com','youtube.com','m.youtube.com'):
            sites=frozenset(['youtube.com','www.youtube.com','m.youtube.com','accounts.google.com'])
        if QMessageBox.question(self,'Remember this site?', 'Open a separate starred tab for '+', '.join(sorted(sites))+'? Cookies and website data can stay on disk. Sign in there. Repeat this action from a normal tab to reopen it. Other destinations require a normal tab.')!=QMessageBox.StandardButton.Yes:return
        if len(self.remembered)>=8 and sites not in self.remembered:
            QMessageBox.information(self,'Trusted site','Restart Aevora before opening more than eight saved profiles.')
            return
        if sites not in self.remembered:
            name='AevoraTrusted-'+hashlib.sha256(','.join(sorted(sites)).encode()).hexdigest()
            saved=QWebEngineProfile(name,self)
            saved.trusted=sites
            watch_cookies(saved)
            saved.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
            saved.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)
            try:saved.setHttpCacheMaximumSize(64*1024*1024)
            except Exception:pass
            saved.cookieStore().setCookieFilter(trust_policy(sites,rule,denied))
            saved.setUrlRequestInterceptor(self.guard)
            saved.downloadRequested.connect(self.transfers.download)
            self.sync_trusted(saved)
            self.remembered[sites]=saved
        tab=self.new(False,self.remembered[sites])
        tab.setUrl(QUrl('https://'+host+'/'))

    def new(self,load=None,profile=None,url=None):
        from printing import AevoraView
        v=AevoraView(self)
        import time
        v.used=time.monotonic()
        p=Page(profile or self.profile,v)
        p.printRequested.connect(lambda v=v: self.print_current(v))
        if profile is not None:p.trusted=profile.trusted
        p.findTextFinished.connect(lambda result:self.search_result(v,result))
        p.fullScreenRequested.connect(lambda request:self.video_full(v,request))
        v.iconChanged.connect(lambda icon:self.page_icon(v,icon))
        p.magnet.connect(self.transfers.offer,Qt.ConnectionType.QueuedConnection)
        v.setPage(p)
        v.urlChanged.connect(lambda url:self.site_settings(v,url))
        p.permissionRequested.connect(lambda permission:permission.deny())
        p.newWindowRequested.connect(lambda req:self.open_link(req,v))
        p.setBackgroundColor(self.palette().window().color())
        v.loadStarted.connect(lambda:self.end_find(False) if v==self.view() else None)
        v.loadStarted.connect(lambda:self.sync() if v==self.view() else None)
        v.urlChanged.connect(lambda url:self.sync() if v==self.view() else None)
        v.titleChanged.connect(lambda title:self.tabs.setTabText(self.tabs.indexOf(v),(('★ ' if hasattr(p,'trusted') else '')+title[:26]).replace('&','&&')))
        def load_change(info):
            result=load_result(info)
            v.last_load=result
            popup=getattr(p,'auth_popup',False)
            if popup and result!='Loading':
                p.steps.append(load_label(info.url())+' • '+result)
                if hasattr(p,'nav_trace'):
                    detail=load_label(info.url())+' • '+safe_target(info.url())+' • '+result
                    if result!='Loaded':
                        detail+=f' ({info.errorCode()} {info.errorDomain().name} {info.errorString()})'
                        params=callback_params(info.url())
                        if params:detail+=' • callback params '+params
                    p.nav_trace.append(detail)
            if self.view() is not v:return
            if popup and result=='Stopped or replaced' and ai_site(info.url())=='claude.ai':
                self.statusBar().showMessage('If Google stalls, use Continue with email in the original Claude tab.',30000)
                return
            if result in ('Loaded','Loading'):
                self.statusBar().clearMessage()
            elif popup or result!='Stopped or replaced':
                self.statusBar().showMessage(result+(' • See Sign-in check' if popup else ''),10000)
        p.loadingChanged.connect(load_change)
        self.tabs.setCurrentIndex(self.tabs.addTab(v,'★ Saved site' if profile is not None else 'New tab' if self.keep_sites else 'Private tab'))
        v.setZoomFactor(self.zoom)
        if load is None:load=self.prefs.value('newtab',True,type=bool)
        if url is not None:v.setUrl(QUrl(url))
        elif load:v.setUrl(QUrl(home_url(self.prefs)))
        else:self.focus_address()
        return v
    def close_signin(self,child,opener):
        index=self.tabs.indexOf(child)
        if index<0 or self.tabs.count()==1:return
        if self.view() is child and any(self.tabs.widget(i) is opener for i in range(self.tabs.count())):
            self.tabs.setCurrentWidget(opener)
        self.remove(index)

    def open_link(self,req,opener):
        url=req.requestedUrl()
        # Google sign-in can open a popup after an async call loses the gesture.
        # The opener must be plain HTTPS and the destination must be the exact
        # Google Accounts origin. All other popups still need a user gesture.
        opened=opener.url()
        auth_gesture=(opened.scheme()=='https' and opened.port(443)==443
                      and not opened.userInfo() and google_identity(url))
        if not req.isUserInitiated() and not auth_gesture:return
        if vendor_site(opener.url()) and (url.isEmpty() or blank_page(url) or vendor_site(url) or vendor_blob(url)):
            # Preserve user-initiated POST bodies, generated documents and opener.
            import weakref
            parent=weakref.ref(opener)
            child=self.new(False,opener.page().profile() if hasattr(opener.page(),"trusted") else None)
            page=child.page()
            page.vendor_child=True
            self.site_settings(child,QUrl('about:blank'))
            page.windowCloseRequested.connect(lambda:self.close_signin(child,parent()),Qt.ConnectionType.QueuedConnection)
            req.openIn(page)
            child.setFocus()
            return
        if opener.url().scheme()=='https' and (google_identity(url) or (ai_site(opener.url()) and (url.isEmpty() or blank_page(url) or login_page(url) and ai_site(url)==ai_site(opener.url())))):
            # Preserve the original popup, POST body and opener for Google Identity.
            import weakref
            parent=weakref.ref(opener)
            child=self.new(False,opener.page().profile() if hasattr(opener.page(),"trusted") else None)
            page=child.page()
            page.steps=deque(maxlen=5)
            page.nav_trace=deque(maxlen=10)
            page.opener_ref=parent
            page.sign_errors=0
            page.errors_by_type=Counter()
            page.google_flow=google_signin_flow(url)
            page.start_counts=self.guard.google_counts.copy()
            windows=self.guard.login_windows
            token=object()
            windows.add(token)
            page.destroyed.connect(lambda *_:windows.discard(token))
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(300000,lambda:windows.discard(token))
            page.block_start=getattr(self.guard,'consent_blocks',0)
            page.ai_enabled=lambda:self.guard.ai
            page.auth_popup=True
            page.accept_auth(url)
            self.check_login.show()
            self.refresh_status()
            page.windowCloseRequested.connect(lambda:self.close_signin(child,parent()),Qt.ConnectionType.QueuedConnection)
            req.openIn(page)
            child.setFocus()
            return
        if req.isUserInitiated() and req.requestedUrl().scheme()=='magnet':
            return self.transfers.offer(req.requestedUrl().toString(QUrl.ComponentFormattingOption.FullyEncoded))
        if url.isEmpty() or blank_page(url) or (url.scheme()=='https' and url.host() and not url.userInfo()):
            import weakref
            parent=weakref.ref(opener)
            child=self.new(False,opener.page().profile() if hasattr(opener.page(),"trusted") else None)
            page=child.page()
            page.opened_window=True
            page.windowCloseRequested.connect(lambda:self.close_signin(child,parent()),Qt.ConnectionType.QueuedConnection)
            req.openIn(page)
            child.setFocus()
    def sync(self):
        current=self.view()
        if current is not None and hasattr(current.page(),'trusted'):
            self.setWindowTitle('Aevora  •  Trusted site  •  Data saved on disk')
        else:
            self.setWindowTitle('Aevora  •  Saved session' if self.keep_sites else 'Aevora  •  Private session')
        if getattr(self,'video_view',None) and self.view()!=self.video_view:self.escape()
        self.check_login.setVisible(bool(self.view() and getattr(self.view().page(),'auth_popup',False)))
        self.refresh_status()
        if hasattr(self,"prompt"):
            self.login_epoch+=1
            self._login_probe_key=None
            self._login_probe_at=0.0
            self.prompt.hide()
            self.dismissed_login=None
        if self.view():
            self.address.setText(bytes(self.view().url().toEncoded()).decode())
            self.address.setCursorPosition(0)
    def go(self):
        raw=self.address.text().strip()
        if raw.lower().startswith('magnet:'):return self.transfers.offer(raw)
        url=destination(raw)
        if url and self.prefs.value("clean",True,type=bool):url=clean(url)
        if url:
            self.view().setFocus()
            self.view().setUrl(url)
        else:
            self.statusBar().showMessage('Enter a search or a valid HTTPS address without credentials.',5000)
    def remove(self,i):
        if self.tabs.count()==1:
            self.close()
        elif i>=0:
            v=self.tabs.widget(i)
            if v is getattr(self,'video_view',None):self.end_video()
            url=v.url()
            if url.scheme()=='https' and not hasattr(v.page(),'trusted') and not getattr(v.page(),'auth_popup',False) and not re.search(r'(?i)oauth|signin|login|callback|token=|code=',url.toString()):
                self.closed.append(url)
            self.tabs.removeTab(i)
            v.deleteLater()
    def closeEvent(self,event):
        if not self.transfers.shutdown():event.ignore();return
        self.sleep_timer.stop()
        self.login_timer.stop()
        self.local_timer.stop()
        self.pair_stop()
        if self.prefs.value('restoreSession',False,type=bool) and self.keep_sites:
            urls=[]
            for i in range(self.tabs.count()):
                v=self.tabs.widget(i)
                raw=v.url().toString(QUrl.ComponentFormattingOption.FullyEncoded)
                profile=v.page().profile()
                if valid(raw) and not profile.isOffTheRecord() and not hasattr(v.page(),'trusted') and not getattr(v.page(),'auth_popup',False) and raw not in urls:
                    urls.append(raw)
            self.prefs.setValue('sessionTabs',json.dumps(urls[:20]))
        else:
            self.prefs.remove('sessionTabs')
        self.prefs.sync()
        self.tabs.deleteLater()
        for saved in self.remembered.values():saved.deleteLater()
        self.profile.deleteLater()
        super().closeEvent(event)

if __name__=='__main__':
    if not target.exists():
        sys.exit('Run python update.py first.')
    if (hasattr(os,"geteuid") and os.geteuid()==0) or os.getenv('QTWEBENGINE_DISABLE_SANDBOX') or '--no-sandbox' in os.getenv('QTWEBENGINE_CHROMIUM_FLAGS',''):
        sys.exit('Use a regular account with sandboxing enabled.')
    app=QApplication(['Aegis'])
    app.setApplicationDisplayName('Aevora Browser')
    from importer import web_url
    external=None
    if len(sys.argv)>1:
        external=web_url(sys.argv[1]) if len(sys.argv)==2 else None
        if not external:sys.exit('Expected one HTTP or HTTPS web link.')
    window=Window(external)
    window.show_startup()
    import release_check
    from PyQt6.QtCore import QTimer
    QTimer.singleShot(5000,lambda:release_check.start(window))
    sys.exit(app.exec())
