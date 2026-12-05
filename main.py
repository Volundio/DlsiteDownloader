"""
DLsite 下载器
基于 dlsite-async 库实现的 DLsite 电子书下载工具
支持登录、浏览购买的图书作品、选择下载
"""

import asyncio
import os
import sys
import json
import time
import logging
import urllib.request
import urllib.parse
from typing import List, Tuple, Dict, Optional
from getpass import getpass

# 设置标准输出编码为UTF-8，解决Windows下中文显示问题
if sys.platform.startswith('win'):
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

try:
    from dlsite_async import PlayAPI, EbookSession, EpubFixedSession, EpubReflowableSession
    from dlsite_async.exceptions import AuthenticationError, DlsiteError
except ImportError:
    print("错误：请先安装依赖库", flush=True)
    print("运行命令：pip install -r requirements.txt", flush=True)
    print("如果还有问题，请尝试：pip install git+https://github.com/bhrevol/dlsite-async.git", flush=True)
    sys.exit(1)


class DLsiteDownloader:
    """DLsite 下载器主类"""
    
    def __init__(self):
        self.play_api = None
        self.book_works = []
        self.user_data_file = "dlsite_user_data.json"  # 合并的用户数据文件
        self.filtered_works = []  # 用于搜索过滤后的作品
        self.search_mode = False  # 是否处于搜索模式
        self.proxy_config = None  # 存储代理配置
        self.setup_logging()
        self.detect_and_setup_proxy()  # 检测并设置系统代理
    
    def setup_logging(self):
        """设置日志系统"""
        # 创建日志记录器
        self.logger = logging.getLogger('DLsiteDownloader')
        self.logger.setLevel(logging.DEBUG)
        
        # 如果已经有处理器，清除它们
        if self.logger.handlers:
            self.logger.handlers.clear()
        
        # 创建文件处理器
        file_handler = logging.FileHandler('dlsite_downloader.log', encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)
        
        # 创建控制台处理器（立即输出）
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.INFO)
        
        # 创建格式化器
        file_formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        console_formatter = logging.Formatter('%(message)s')
        
        # 设置格式化器
        file_handler.setFormatter(file_formatter)
        console_handler.setFormatter(console_formatter)
        
        # 添加处理器
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)
        
        # 强制刷新输出
        for handler in self.logger.handlers:
            if isinstance(handler, logging.StreamHandler):
                handler.stream.flush()
        
        self.user_info("日志系统已启用，详细信息保存到 dlsite_downloader.log")
    
    def user_info(self, message):
        """用户信息输出，立即显示并记录日志"""
        self.logger.info(message)
        # 强制刷新所有StreamHandler
        for handler in self.logger.handlers:
            if isinstance(handler, logging.StreamHandler):
                handler.stream.flush()
    
    def user_error(self, message):
        """用户错误信息输出，立即显示并记录日志"""
        self.logger.error(message)
        # 强制刷新所有StreamHandler
        for handler in self.logger.handlers:
            if isinstance(handler, logging.StreamHandler):
                handler.stream.flush()
    
    def user_debug(self, message):
        """调试信息输出，仅记录到文件"""
        self.logger.debug(message)
    
    def detect_and_setup_proxy(self) -> None:
        """检测并设置系统代理"""
        try:
            self.user_info("检测系统代理设置...")
            
            # 检测 Windows 系统代理
            proxy_info = self.get_windows_proxy()
            
            if proxy_info:
                proxy_url, proxy_description = proxy_info
                self.user_info(f"检测到系统代理：{proxy_description}")
                
                # 测试代理连接
                if self.test_proxy_connection(proxy_url):
                    self.proxy_config = proxy_url
                    self.logger.info(f"检测到系统代理并测试通过：{proxy_url}")
                else:
                    self.user_info(f"代理连接测试失败，将尝试直连")
                    self.logger.warning(f"代理连接测试失败：{proxy_url}")
                    self.proxy_config = None
            else:
                # 尝试通过环境变量检测代理
                env_proxy = self.get_env_proxy()
                if env_proxy:
                    self.user_info(f"检测到环境变量代理：{env_proxy}")
                    if self.test_proxy_connection(env_proxy):
                        self.proxy_config = env_proxy
                        self.user_info(f"将使用环境变量代理：{env_proxy}")
                        self.logger.info(f"使用环境变量代理并测试通过：{env_proxy}")
                    else:
                        self.user_info(f"环境变量代理连接测试失败，将尝试直连")
                        self.logger.warning(f"环境变量代理连接测试失败：{env_proxy}")
                        self.proxy_config = None
                else:
                    self.user_info("未检测到系统代理设置")
                    self.logger.info("未检测到系统代理")
                    
        except Exception as e:
            self.user_error(f"代理检测出错：{str(e)}")
            self.logger.warning(f"代理检测失败：{str(e)}")
            self.proxy_config = None
    
    def get_windows_proxy(self) -> Optional[Tuple[str, str]]:
        """获取 Windows 系统代理设置"""
        try:
            import winreg
            
            # 尝试读取 Windows 注册表中的代理设置
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 
                               r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as key:
                try:
                    # 检查是否启用了代理
                    proxy_enable = winreg.QueryValueEx(key, "ProxyEnable")[0]
                    if proxy_enable:
                        # 获取代理服务器地址
                        proxy_server = winreg.QueryValueEx(key, "ProxyServer")[0]
                        
                        # 解析代理地址
                        if '=' in proxy_server:
                            # 如果有协议特定的代理设置
                            proxy_dict = {}
                            for proxy_entry in proxy_server.split(';'):
                                if '=' in proxy_entry:
                                    protocol, address = proxy_entry.split('=', 1)
                                    proxy_dict[protocol] = address
                            
                            # 优先使用 HTTP 代理
                            if 'http' in proxy_dict:
                                proxy_url = f"http://{proxy_dict['http']}"
                                return proxy_url, f"HTTP 代理 - {proxy_dict['http']}"
                            elif 'https' in proxy_dict:
                                proxy_url = f"http://{proxy_dict['https']}"
                                return proxy_url, f"HTTPS 代理 - {proxy_dict['https']}"
                        else:
                            # 单一代理服务器
                            proxy_url = f"http://{proxy_server}"
                            return proxy_url, f"代理服务器 - {proxy_server}"
                except FileNotFoundError:
                    pass
                    
        except ImportError:
            # 如果不是 Windows 系统或无法导入 winreg
            pass
        except Exception as e:
            self.logger.debug(f"读取 Windows 代理设置失败：{str(e)}")
            
        return None
    
    def get_env_proxy(self) -> Optional[str]:
        """从环境变量获取代理设置"""
        try:
            # 检查常见的代理环境变量
            proxy_vars = ['HTTP_PROXY', 'http_proxy', 'HTTPS_PROXY', 'https_proxy']
            
            for var in proxy_vars:
                proxy = os.environ.get(var)
                if proxy:
                    return proxy
                    
        except Exception as e:
            self.logger.debug(f"读取环境变量代理失败：{str(e)}")
            
        return None
    
    def test_proxy_connection(self, proxy_url: str) -> bool:
        """测试代理连接是否可用"""
        try:
            import socket
            import urllib.request
            from urllib.parse import urlparse
            
            # 解析代理地址
            parsed = urlparse(proxy_url)
            proxy_host = parsed.hostname
            proxy_port = parsed.port
            
            if not proxy_host or not proxy_port:
                self.logger.debug(f"代理地址解析失败：{proxy_url}")
                return False
            
            # 先测试代理服务器是否可达
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(5)  # 5秒超时
                result = sock.connect_ex((proxy_host, proxy_port))
                sock.close()
                
                if result != 0:
                    self.logger.debug(f"代理服务器不可达：{proxy_host}:{proxy_port}")
                    return False
                    
            except Exception as e:
                self.logger.debug(f"代理连接测试失败：{str(e)}")
                return False
            
            # 如果基本连接测试通过，尝试通过代理访问一个简单的网站
            try:
                proxy_handler = urllib.request.ProxyHandler({
                    'http': proxy_url,
                    'https': proxy_url
                })
                opener = urllib.request.build_opener(proxy_handler)
                
                # 设置超时
                request = urllib.request.Request('http://httpbin.org/ip')
                request.add_header('User-Agent', 'DLsite-Downloader/1.0')
                
                with opener.open(request, timeout=10) as response:
                    if response.status == 200:
                        self.logger.debug(f"代理连接测试成功：{proxy_url}")
                        return True
                        
            except Exception as e:
                self.logger.debug(f"代理HTTP测试失败：{str(e)}")
                # 即使HTTP测试失败，如果基本连接成功，仍然尝试使用代理
                # 因为可能是目标网站不可达的问题
                self.logger.debug("基本连接成功，将尝试使用代理")
                return True
                
        except Exception as e:
            self.logger.debug(f"代理测试出错：{str(e)}")
            
        return False
    
    def create_play_api(self) -> PlayAPI:
        """创建配置了代理的 PlayAPI 实例"""
        try:
            if self.proxy_config:
                print(f"使用代理配置：{self.proxy_config}")
                self.logger.info(f"创建 PlayAPI 实例，使用代理：{self.proxy_config}")
                
                # 创建带代理的 PlayAPI 实例
                # 注意：需要检查 dlsite-async 库的具体 API
                try:
                    # 尝试使用代理参数创建 PlayAPI
                    return PlayAPI(proxy=self.proxy_config)
                except TypeError:
                    # 如果 PlayAPI 不支持 proxy 参数，尝试其他方法
                    print("PlayAPI 不支持直接代理参数，将尝试设置环境变量")
                    
                    # 解析代理 URL
                    from urllib.parse import urlparse
                    parsed = urlparse(self.proxy_config)
                    
                    if parsed.hostname and parsed.port:
                        # 设置环境变量
                        proxy_env = f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"
                        os.environ['HTTP_PROXY'] = proxy_env
                        os.environ['HTTPS_PROXY'] = proxy_env
                        print(f"已设置代理环境变量：{proxy_env}")
                        self.logger.info(f"设置代理环境变量：{proxy_env}")
                    
                    return PlayAPI()
            else:
                print("使用直连模式")
                self.logger.info("创建 PlayAPI 实例，直连模式")
                return PlayAPI()
                
        except Exception as e:
            print(f"创建 PlayAPI 时出错：{str(e)}")
            print("将使用默认配置")
            self.logger.warning(f"创建 PlayAPI 失败，使用默认配置：{str(e)}")
            return PlayAPI()
    
    def save_user_data(self, save_credentials: bool = False, save_session: bool = False, 
                      username: str = None, password: str = None) -> None:
        """保存用户数据到本地文件"""
        try:
            # 加载现有数据
            user_data = self.load_user_data() or {}
            
            # 更新凭据信息
            if save_credentials and username and password:
                user_data["credentials"] = {
                    "username": username,
                    "password": password,
                    "last_login": time.time()
                }
                self.user_info("账号密码已保存")
            
            # 更新会话信息
            if save_session and self.play_api and hasattr(self.play_api, 'session'):
                session_data = {}
                session = self.play_api.session

                # 保存 cookies（兼容 dlsite-async>=1.0 的 curl_cffi AsyncSession 与旧版 aiohttp）
                cookies = {}
                if hasattr(session, 'cookies') and hasattr(session.cookies, 'jar'):
                    for idx, cookie in enumerate(session.cookies.jar):
                        key = f"{cookie.domain}:{cookie.path}:{cookie.name}" if cookie.domain else f"{idx}:{cookie.name}"
                        cookies[key] = {
                            'name': cookie.name,
                            'value': cookie.value,
                            'domain': cookie.domain or '',
                            'path': cookie.path or '/',
                            'secure': bool(getattr(cookie, 'secure', False)),
                        }
                    session_data['cookies'] = cookies
                elif hasattr(session, 'cookie_jar'):
                    for cookie in session.cookie_jar:
                        cookies[cookie.key] = {
                            'name': cookie.key,
                            'value': cookie.value,
                            'domain': cookie['domain'],
                            'path': cookie['path']
                        }
                    session_data['cookies'] = cookies

                # 保存其他会话信息
                if hasattr(self.play_api, '_headers'):
                    session_data['headers'] = dict(self.play_api._headers)
                elif hasattr(session, 'headers') and session.headers:
                    session_data['headers'] = dict(session.headers)
                elif hasattr(session, '_default_headers'):
                    session_data['headers'] = dict(session._default_headers)

                # 保存时间戳
                session_data['timestamp'] = time.time()
                user_data["session"] = session_data
                self.user_info("会话信息已保存")
            
            # 保存到文件
            with open(self.user_data_file, 'w', encoding='utf-8') as f:
                json.dump(user_data, f, indent=2, ensure_ascii=False)
            self.user_info(f"用户数据已保存到 {self.user_data_file}")
            
        except Exception as e:
            self.user_error(f"保存用户数据失败：{str(e)}")
    
    def load_user_data(self) -> Optional[Dict]:
        """从本地文件加载用户数据"""
        try:
            if os.path.exists(self.user_data_file):
                with open(self.user_data_file, 'r', encoding='utf-8') as f:
                    user_data = json.load(f)
                return user_data
        except Exception as e:
            self.user_debug(f"加载用户数据失败：{str(e)}")
        return None
    
    def load_credentials(self) -> Optional[Dict[str, str]]:
        """从用户数据中加载凭据"""
        user_data = self.load_user_data()
        if user_data and "credentials" in user_data:
            self.user_debug(f"从 {self.user_data_file} 加载已保存的凭据")
            return user_data["credentials"]
        return None
    
    def load_session(self) -> bool:
        """检查本地是否保存有会话 Cookie 数据"""
        try:
            user_data = self.load_user_data()
            if user_data and "session" in user_data:
                session_data = user_data["session"]
                if session_data.get('cookies'):
                    self.user_debug(f"从 {self.user_data_file} 检测到已保存的 Cookie 会话")
                    return True
        except Exception as e:
            self.user_debug(f"加载会话失败：{str(e)}")
        return False

    async def restore_session(self) -> str:
        """尝试恢复并向服务端验证已保存的会话 Cookie
        返回状态: 'ok' | 'none' | 'expired'
        """
        if not self.load_session():
            return "none"
        user_data = self.load_user_data() or {}
        cookies_data = user_data.get("session", {}).get("cookies", {})
        if not cookies_data:
            return "none"

        self.user_info("检测到本地保存的 Cookie，正在验证有效性...")
        api = self.create_play_api()
        try:
            if hasattr(api.session, "cookies") and hasattr(api.session.cookies, "set"):
                for key, item in cookies_data.items():
                    name = item.get("name") or key
                    value = item.get("value", "")
                    domain = item.get("domain", "") or ".dlsite.com"
                    path = item.get("path", "/")
                    secure = bool(item.get("secure", False))
                    api.session.cookies.set(name, value, domain=domain, path=path, secure=secure)
            count, _, _ = await api._get_product_count(0)
            api._authed = True
            self.play_api = api
            self.user_info(f"本地 Cookie 验证通过！（已购项目：{count}）")
            return "ok"
        except Exception as e:
            self.user_debug(f"本地保存的 Cookie 验证未通过：{e}")
            await api.close()
            resp = getattr(e, "response", None)
            status_code = getattr(resp, "status_code", None) if resp is not None else None
            if status_code in (401, 403):
                self.clear_saved_data(clear_credentials=False, clear_session=True)
            return "expired"

    @staticmethod
    def parse_cookie_string(raw_cookie: str) -> Dict[str, str]:
        """解析浏览器复制的整段 Cookie 请求头，或直接粘贴的 __DLsite_SID 值"""
        cleaned = raw_cookie.strip().strip('"').strip("'").strip("“").strip("”").strip().strip(";").strip()
        if not cleaned:
            return {}
        if cleaned.lower().startswith("cookie:"):
            cleaned = cleaned.split(":", 1)[1].strip()
            if not cleaned:
                return {}

        # 兼容从浏览器 DevTools Application 表格整行复制（制表符分隔：__DLsite_SID\t<value>\t...）
        if "\t" in cleaned and "=" not in cleaned:
            cols = [c.strip() for c in cleaned.split("\t") if c.strip()]
            if len(cols) >= 2 and cols[0] == "__DLsite_SID":
                return {"__DLsite_SID": cols[1]}
            if len(cols) == 1:
                return {"__DLsite_SID": cols[0]}

        cookies: Dict[str, str] = {}
        for part in cleaned.replace("\r", "").replace("\n", ";").split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k:
                    cookies[k] = v

        # 若未包含键值对（用户直接粘贴了 __DLsite_SID 的纯值），自动作为 __DLsite_SID 处理
        if not cookies and "=" not in cleaned and not any(ch.isspace() for ch in cleaned):
            cookies["__DLsite_SID"] = cleaned

        return cookies

    async def login_with_cookie_string(self, raw_cookie: str, save_session: bool = True) -> bool:
        """使用浏览器抓取的 Cookie 字符串直接建立 PlayAPI 会话"""
        cookies = self.parse_cookie_string(raw_cookie)
        if not cookies:
            self.user_error("未解析到有效的 Cookie 内容")
            return False

        api = self.create_play_api()
        try:
            for name, value in cookies.items():
                api.session.cookies.set(name, value, domain=".dlsite.com", path="/")
            count, _, _ = await api._get_product_count(0)
            api._authed = True
            self.play_api = api
            self.user_info(f"Cookie 会话验证成功！（检测到账户已购项目：{count}）")
            if save_session:
                self.save_user_data(save_session=True)
            return True
        except Exception as e:
            await api.close()
            self.user_error(f"Cookie 登录验证失败：{e}")
            return False

    @staticmethod
    def _is_cloudflare_challenge(err: Exception) -> bool:
        """检测异常是否由 Cloudflare 人机验证挑战 (HTTP 403) 引起"""
        resp = getattr(err, "response", None)
        if resp is not None:
            status_code = getattr(resp, "status_code", None)
            headers = getattr(resp, "headers", {}) or {}
            cf_mitigated = headers.get("cf-mitigated", "") if hasattr(headers, "get") else ""
            if status_code == 403 and cf_mitigated == "challenge":
                return True
            text = getattr(resp, "text", "") or ""
            if status_code == 403 and ("Just a moment..." in text or "challenges.cloudflare.com" in text):
                return True
        return False
    
    def clear_saved_data(self, clear_credentials: bool = True, clear_session: bool = True) -> None:
        """清除保存的凭据和会话信息"""
        try:
            if os.path.exists(self.user_data_file):
                user_data = self.load_user_data() or {}
                
                if clear_credentials and "credentials" in user_data:
                    user_data.pop("credentials", None)
                    print("已清除保存的账号密码")
                
                if clear_session and "session" in user_data:
                    user_data.pop("session", None)
                    print("已清除保存的会话信息")
                
                if not user_data:
                    # 如果文件为空，直接删除
                    os.remove(self.user_data_file)
                    print(f"已删除 {self.user_data_file}")
                else:
                    # 否则保存剩余数据
                    with open(self.user_data_file, 'w', encoding='utf-8') as f:
                        json.dump(user_data, f, indent=2, ensure_ascii=False)
                    print(f"已更新 {self.user_data_file}")
            
            # 兼容性：清理旧文件
            for old_file in ["dlsite_credentials.json", "dlsite_session.json"]:
                if os.path.exists(old_file):
                    os.remove(old_file)
                    print(f"已删除旧文件：{old_file}")
                    
        except Exception as e:
            print(f"清除数据失败：{str(e)}")
        
    async def _login_with_password(self) -> bool:
        """账号密码登录流程（优先尝试本地已保存凭据，否则手动输入）"""
        saved_credentials = self.load_credentials()
        if saved_credentials:
            username = saved_credentials.get('username')
            password = saved_credentials.get('password')
            if username and password:
                try:
                    self.user_info("检测到已保存的账号密码，正在尝试登录...")
                    self.play_api = self.create_play_api()
                    await self.play_api.login(username, password)
                    self.user_info("账号密码自动登录成功！")
                    self.save_user_data(save_session=True)
                    return True
                except Exception as e:
                    if self.play_api:
                        await self.play_api.close()
                        self.play_api = None
                    if self._is_cloudflare_challenge(e):
                        self.user_error(
                            "账号密码登录被拦截：login.dlsite.com 触发了 Cloudflare 人机验证挑战 "
                            "(HTTP 403, cf-mitigated: challenge)。"
                        )
                        self.user_info("已保留本地保存的账号凭据。")
                        print("\n请粘贴浏览器完整 Cookie 字符串或 __DLsite_SID 的值直接登录（直接回车退出）：")
                        cookie_input = input("Cookie / __DLsite_SID：").strip()
                        if cookie_input:
                            return await self.login_with_cookie_string(cookie_input, save_session=True)
                        return False
                    self.user_error(f"已保存的账号密码登录失败：{str(e)}")
                    if isinstance(e, AuthenticationError):
                        print("保存的账号或密码无效，将清除凭据并改用手动输入...")
                        self.clear_saved_data(clear_credentials=True, clear_session=False)
                    else:
                        print("将尝试手动输入账号密码（已保留原保存凭据）...")

        print("\n请输入您的 DLsite 账号密码：")
        while True:
            username = input("用户名/邮箱：").strip()
            if username:
                break
            print("用户名不能为空，请重新输入")

        while True:
            password = getpass("密码：")
            if password:
                break
            print("密码不能为空，请重新输入")

        try:
            print("正在登录中...")
            self.play_api = self.create_play_api()
            await self.play_api.login(username, password)
            print("登录成功！")

            save_credentials = input("\n是否保存账号密码以便下次 Cookie 失效时自动登录？(y/n)：").strip().lower() in ['y', 'yes', '是']
            self.save_user_data(
                save_credentials=save_credentials,
                save_session=True,
                username=username if save_credentials else None,
                password=password if save_credentials else None
            )
            return True

        except Exception as e:
            if self.play_api:
                await self.play_api.close()
                self.play_api = None
            if self._is_cloudflare_challenge(e):
                self.user_error(
                    "登录被拦截：login.dlsite.com 触发了 Cloudflare 人机验证挑战 "
                    "(HTTP 403, cf-mitigated: challenge)，纯 HTTP 客户端无法自动通过人机验证。"
                )
                print("\n请粘贴浏览器完整 Cookie 字符串或 __DLsite_SID 的值直接进入（直接回车退出）：")
                cookie_input = input("Cookie / __DLsite_SID：").strip()
                if cookie_input:
                    return await self.login_with_cookie_string(cookie_input, save_session=True)
            else:
                print(f"登录失败：{str(e)}")
            return False

    async def login(self) -> bool:
        """用户登录功能：
        1. 若本地已存储 Cookie，优先验证并复用；若该 Cookie 已失效，自动回退账号密码登录。
        2. 若本地无已存储 Cookie，优先提示手动输入 Cookie（成功直接存储），跳过或失效则使用账号密码登录。
        """
        self.user_info("=" * 50)
        self.user_info("欢迎使用 DLsite 下载器")
        self.user_info("=" * 50)

        # 1. 优先尝试恢复本地已存储的 Cookie
        session_status = await self.restore_session()
        if session_status == "ok":
            return True
        if session_status == "expired":
            self.user_info("本地保存的 Cookie 已失效，切换为账号密码登录...")
            return await self._login_with_password()

        # 2. 本地无保存的 Cookie 时，优先支持手动输入 Cookie，验证成功直接存储
        print("\n[优先登录方式] 请粘贴浏览器已登录 DLsite 的完整 Cookie 或 __DLsite_SID 的值")
        print("提示：验证成功后将直接保存到本地；若直接回车跳过或 Cookie 无效，将自动切换账号密码登录")
        cookie_input = input("Cookie / __DLsite_SID（直接回车改用账号密码登录）：").strip()
        if cookie_input:
            if await self.login_with_cookie_string(cookie_input, save_session=True):
                return True
            self.user_info("输入的 Cookie 无效或已失效，切换为账号密码登录...")

        # 3. 回退到账号密码登录
        return await self._login_with_password()
    
    async def get_purchased_books(self) -> List:
        """获取用户购买的图书类作品"""
        self.user_info("\n正在获取您购买的作品...")
        
        try:
            # 获取所有购买记录
            purchases = []
            async for work, release_date in self.play_api.purchases():
                purchases.append((work, release_date))
            
            # 筛选图书类作品
            self.book_works = [
                (work, release_date) for work, release_date in purchases
                if work.work_type in ["MNG", "BOOK"]
            ]
            
            self.user_info(f"找到 {len(self.book_works)} 个图书类作品")
            return self.book_works
            
        except Exception as e:
            print(f"获取作品列表失败：{str(e)}")
            return []
    
    def display_books(self, page: int = 1, per_page: int = 200) -> dict:
        """分页显示图书作品列表"""
        if not self.book_works:
            print("您还没有购买任何图书类作品。")
            return {"total_pages": 0, "current_page": 0, "has_next": False, "has_prev": False}
        
        # 获取当前应该显示的作品列表
        current_works = self.get_current_works_list()
        
        if not current_works and self.search_mode:
            print("没有找到匹配的作品。")
            return {"total_pages": 0, "current_page": 0, "has_next": False, "has_prev": False}
        
        total_works = len(current_works)
        total_pages = (total_works + per_page - 1) // per_page  # 向上取整
        
        # 确保页码在有效范围内
        page = max(1, min(page, total_pages))
        
        start_idx = (page - 1) * per_page
        end_idx = min(start_idx + per_page, total_works)
        current_page_works = current_works[start_idx:end_idx]
        
        print("\n" + "=" * 80)
        if self.search_mode:
            print(f"搜索结果 (第 {page}/{total_pages} 页，共 {total_works} 部)")
        else:
            print(f"您购买的图书类作品 (第 {page}/{total_pages} 页，共 {total_works} 部)")
        print("=" * 80)
        print("提示：程序会自动尝试下载所有可用文件")
        user_data = self.load_user_data()
        if user_data:
            info_parts = []
            if "credentials" in user_data:
                info_parts.append("账号密码")
            if "session" in user_data:
                info_parts.append("会话信息")
            if info_parts:
                print(f"已保存{' 和 '.join(info_parts)}，下次启动将自动登录")
        print("=" * 80)
        
        for i, (work, release_date) in enumerate(current_page_works):
            global_idx = start_idx + i + 1
            print(f"{global_idx:3d}. [{work.product_id}] {work.work_name}")
            release_str = release_date.strftime('%Y-%m-%d') if release_date else '未知'
            print(f"     发售日期：{release_str}")
            print(f"     作品类型：{work.work_type}")
            print("-" * 80)
        
        # 显示分页信息
        if total_pages > 1:
            print(f"\n分页导航：")
            nav_info = []
            if page > 1:
                nav_info.append("输入 'prev' 或 'p' 查看上一页")
            if page < total_pages:
                nav_info.append("输入 'next' 或 'n' 查看下一页")
            if nav_info:
                print("  " + " | ".join(nav_info))
            print(f"  输入 'page X' 跳转到第 X 页 (1-{total_pages})")
        
        return {
            "total_pages": total_pages,
            "current_page": page,
            "has_next": page < total_pages,
            "has_prev": page > 1,
            "total_works": total_works
        }
    
    def search_works(self, keyword: str) -> int:
        """搜索作品
        返回匹配的作品数量
        """
        keyword_lower = keyword.lower()
        self.filtered_works = []
        
        for work, release_date in self.book_works:
            # 在作品名称和产品ID中搜索
            if (keyword_lower in work.work_name.lower() or 
                keyword_lower in work.product_id.lower()):
                self.filtered_works.append((work, release_date))
        
        self.search_mode = len(self.filtered_works) > 0
        return len(self.filtered_works)
    
    def get_current_works_list(self):
        """获取当前应该显示的作品列表"""
        return self.filtered_works if self.search_mode else self.book_works
    
    def get_user_choice(self, page_info: dict) -> tuple:
        """获取用户选择的作品序号或分页命令
        返回: (action_type, value)
        action_type: 'download', 'exit', 'clear', 'next_page', 'prev_page', 'goto_page'
        """
        while True:
            try:
                print(f"\n请选择操作：")
                print(f"  输入作品序号 (1-{len(self.book_works)}) 下载作品")
                print(f"  输入 0 退出程序")
                print(f"  输入 'c' (clear) 清除所有保存的登录信息")
                print(f"  输入 's 关键词' 搜索作品")
                if self.search_mode:
                    print(f"  输入 'q' (quit) 退出搜索模式")
                
                
                choice = input("请选择：").strip().lower()
                
                if choice == "0":
                    return ("exit", 0)
                elif choice in ['c', 'clear']:
                    self.clear_saved_data()
                    continue
                elif choice in ['q', 'quit', 'reset'] and self.search_mode:
                    return ("reset_search", 0)
                elif choice.startswith('s ') or choice.startswith('search '):
                    # 获取关键词部分
                    keyword_parts = choice.split(' ', 1)
                    keyword = keyword_parts[1].strip() if len(keyword_parts) > 1 else ""
                    if keyword:
                        return ("search", keyword)
                    else:
                        print("请输入搜索关键词，例如：s 关键词")
                        continue
                elif choice in ['next', 'n'] and page_info["has_next"]:
                    return ("next_page", page_info["current_page"] + 1)
                elif choice in ['prev', 'p'] and page_info["has_prev"]:
                    return ("prev_page", page_info["current_page"] - 1)
                elif choice.startswith('page '):
                    try:
                        target_page = int(choice.split()[1])
                        if 1 <= target_page <= page_info["total_pages"]:
                            return ("goto_page", target_page)
                        else:
                            print(f"页码必须在 1 到 {page_info['total_pages']} 之间")
                            continue
                    except (IndexError, ValueError):
                        print("格式错误，请使用 'page X' 格式，例如 'page 3'")
                        continue
                else:
                    try:
                        choice_num = int(choice)
                        max_num = len(self.get_current_works_list())
                        if 1 <= choice_num <= max_num:
                            # 如果在搜索模式，需要找到对应的原始索引
                            if self.search_mode:
                                selected_work = self.filtered_works[choice_num - 1][0]
                                # 在原始列表中找到这个作品的索引
                                for i, (work, _) in enumerate(self.book_works):
                                    if work.product_id == selected_work.product_id:
                                        return ("download", i)
                            else:
                                return ("download", choice_num - 1)  # 转换为数组索引
                        else:
                            print(f"请输入 1 到 {max_num} 之间的数字")
                    except ValueError:
                        print("请输入有效的数字或命令")
                        
            except Exception as e:
                print(f"输入处理出错：{str(e)}")
                print("请重新输入")
    
    async def download_work(self, work_index: int) -> bool:
        """下载指定的作品
        
        支持以下 PlayFile 类型：
          - ebook_fixed / ebook_webtoon / voicecomic_v2 → EbookSession（含音频）
          - epub                                        → EpubSession（含解扰）
          - image                                       → download_playfile（含解扰）
          - pdf / 其他                                  → download_playfile（直接下载）
        """
        work, _ = self.book_works[work_index]
        product_id = work.product_id
        work_name = work.work_name
        
        print(f"\n开始下载：{work_name} (ID: {product_id})")
        
        try:
            # 获取下载令牌
            print("正在获取下载令牌...")
            token = await self.play_api.download_token(product_id)
            
            # 获取作品文件树
            print("正在获取文件信息...")
            tree = await self.play_api.ziptree(token)
            
            # 创建下载目录
            safe_name = "".join(c for c in work_name if c.isalnum() or c in (' ', '-', '_')).rstrip()
            download_dir = f"downloads/{safe_name}_{product_id}"
            os.makedirs(download_dir, exist_ok=True)
            
            # 检查所有可用文件
            all_files = list(tree.items())
            
            self.logger.info(f"作品 {product_id} 文件分析开始")
            self.logger.debug(f"总共找到 {len(all_files)} 个文件")
            
            if not all_files:
                print("该作品没有任何可下载的文件")
                print("\n可能的原因:")
                print("   1. 该作品仅支持 DLsite Play 在线阅览")
                print("   2. 作品可能已被下架或限制访问")
                print("   3. 网络连接问题")
                self.logger.warning(f"作品 {product_id} 没有找到任何文件")
                return False
            
            # ─── 基于 playfile.type 及内部数据的精确分类 ─────────────────────────
            # playfile.type 由 dlsite-async 库从服务端 JSON 直接赋值。
            # 分类规则：
            # 1. Ebook Viewer: is_ebook == True
            # 2. Epub Viewer: is_epub == True
            # 3. Legacy Viewer (多页型): playfile.files 包含 "page" 数组。
            #    (常见于 DLsite 在线可完整阅览的 pdf 或 image 画集。此时无法直接获取原始文件。)
            # 4. Legacy Viewer (单文件/直接文件): playfile.files 包含 "optimized"
            # 5. 其他无法下载的残存属性文件。
            from dlsite_async.play.models import PlayFile as _AsyncPlayFile

            ebook_files = []        # EbookSession 
            epub_fixed_files  = []  # EpubFixedSession (固定版式)
            epub_reflowable_files = [] # EpubReflowableSession (流式)
            legacy_page_files = []  # 多页图片合集 (download_playfile 遍历解扰)
            direct_files = []       # 单一图片、文档等 (download_playfile 直下)

            for filename, playfile in all_files:
                ptype = playfile.type
                if playfile.is_ebook:
                    ebook_files.append((filename, playfile))
                    self.logger.debug(f"{filename}  [type={ptype}] → EbookSession")
                elif getattr(playfile, "is_epub_fixed", getattr(playfile, "is_epub", False)):
                    epub_fixed_files.append((filename, playfile))
                    self.logger.debug(f"{filename}  [type={ptype}] → EpubFixedSession")
                elif getattr(playfile, "is_epub_reflowable", False):
                    epub_reflowable_files.append((filename, playfile))
                    self.logger.debug(f"{filename}  [type={ptype}] → EpubReflowableSession")
                elif "page" in playfile.files and isinstance(playfile.files["page"], list):
                    legacy_page_files.append((filename, playfile))
                    self.logger.debug(f"{filename}  [type={ptype}, pages={len(playfile.files['page'])}] → Legacy Pages")
                elif "optimized" in playfile.files:
                    direct_files.append((filename, playfile))
                    has_crypt = bool(playfile.files.get("optimized", {}).get("crypt"))
                    self.logger.debug(
                        f"{filename}  [type={ptype}, crypt={has_crypt}] → download_playfile"
                    )
                else:
                    self.logger.warning(f"无法处理的文件格式: {filename} (无 page 也无 optimized)")

            self.logger.info(
                f"分类: ebook={len(ebook_files)}, epub_fixed={len(epub_fixed_files)}, epub_reflow={len(epub_reflowable_files)}, "
                f"legacy_pages={len(legacy_page_files)}, direct={len(direct_files)}"
            )

            # ─── 显示文件列表 ────────────────────────────────────────────
            type_label = {
                "ebook_fixed":    "Ebook (固定版式)",
                "ebook_webtoon":  "Ebook (条漫)",
                "voicecomic_v2":  "Ebook (有声漫画)",
                "epub":           "EPUB",
                "image":          "图片",
                "pdf":            "PDF"
            }
            print(f"文件分析结果（共 {len(all_files)} 个）：")
            if ebook_files:
                print(f"  Ebook 文件：{len(ebook_files)} 个")
            if epub_fixed_files:
                print(f"  EPUB文件 (固定版式)：{len(epub_fixed_files)} 个")
            if epub_reflowable_files:
                print(f"  EPUB文件 (流式)：{len(epub_reflowable_files)} 个")
            if legacy_page_files:
                print(f"  在线阅览画集/漫画 (多页)：{len(legacy_page_files)} 个")
            if direct_files:
                print(f"  直接下载文件：{len(direct_files)} 个")

            print("\n完整文件列表：")
            for filename, playfile in all_files:
                label = type_label.get(playfile.type, playfile.type)
                if "page" in playfile.files:
                    label += f"（多页合集: {len(playfile.files['page'])} 页）"
                elif playfile.files.get("optimized", {}).get("crypt"):
                    label += "（加密）"
                print(f"  - {filename} [{label}]")

            print(f"\n是否下载所有 {len(all_files)} 个文件？")
            choice = input("输入 y 继续下载，输入 n 取消：").strip().lower()
            if choice not in ['y', 'yes', '是']:
                print("已取消下载")
                return False

            print(f"\n开始下载 {len(all_files)} 个文件...")
            downloaded_count = 0

            # ─── 1. Ebook 类型（EbookSession） ───────────────────────────
            if ebook_files:
                print(f"\n[Ebook] 处理 {len(ebook_files)} 个文件...")
                for file_idx, (filename, playfile) in enumerate(ebook_files, 1):
                    label = type_label.get(playfile.type, playfile.type)
                    print(f"  [{file_idx}/{len(ebook_files)}] {filename}  ({label})")
                    ebook_dir = os.path.join(
                        download_dir,
                        f"ebook_{os.path.splitext(os.path.basename(filename))[0]}"
                    )
                    try:
                        async with EbookSession(self.play_api, tree, playfile) as ebook:
                            page_count = ebook.page_count
                            print(f"    页数：{page_count}")
                            for page_num in range(page_count):
                                print(
                                    f"    下载页面 {page_num + 1}/{page_count}...",
                                    end="\r"
                                )
                                await ebook.download_page(
                                    page_num, ebook_dir, mkdir=True, force=True
                                )
                            print(f"    ✓ 完成 {page_count} 页")
                            downloaded_count += 1
                    except Exception as e:
                        self.logger.error(f"EbookSession 失败：{filename} - {e}")
                        print(f"    ✗ 下载失败：{e}")

            # ─── 2a. EPUB 固定版式（EpubFixedSession） ───────────────────
            if epub_fixed_files:
                print(f"\n[EPUB固定] 处理 {len(epub_fixed_files)} 个文件...")
                for file_idx, (filename, playfile) in enumerate(epub_fixed_files, 1):
                    print(f"  [{file_idx}/{len(epub_fixed_files)}] {filename}")
                    epub_dir = os.path.join(
                        download_dir,
                        f"epub_fixed_{os.path.splitext(os.path.basename(filename))[0]}"
                    )
                    try:
                        async with EpubFixedSession(self.play_api, tree, playfile) as epub:
                            page_count = epub.page_count
                            print(f"    页数：{page_count}")
                            for page_num in range(page_count):
                                print(
                                    f"    下载页面 {page_num + 1}/{page_count}...",
                                    end="\r"
                                )
                                await epub.download_page(
                                    page_num, epub_dir,
                                    mkdir=True, descramble=True, force=True
                                )
                            print(f"    ✓ 完成 {page_count} 页")
                            downloaded_count += 1
                    except Exception as e:
                        self.logger.error(f"EpubFixedSession 失败：{filename} - {e}")
                        print(f"    ✗ 下载失败：{e}")

            # ─── 2b. EPUB 流式版式（EpubReflowableSession） ──────────────
            if epub_reflowable_files:
                print(f"\n[EPUB流式] 处理 {len(epub_reflowable_files)} 个文件...")
                for file_idx, (filename, playfile) in enumerate(epub_reflowable_files, 1):
                    print(f"  [{file_idx}/{len(epub_reflowable_files)}] {filename}")
                    epub_dir = os.path.join(download_dir, "epub_reflowable")
                    try:
                        async with EpubReflowableSession(self.play_api, tree, playfile) as epub:
                            print("    下载并提取流式 EPUB 文件...", end="\r")
                            # 流式 epub 支持直接下载完整文件结构
                            await epub.download_epub(epub_dir, mkdir=True, force=True)
                            print(f"    ✓ 下载提取完成" + " "*10)
                            downloaded_count += 1
                    except Exception as e:
                        self.logger.error(f"EpubReflowableSession 失败：{filename} - {e}")
                        print(f"    ✗ 下载失败：{e}")

            # ─── 3. Legacy Page Files (处理多页在线画集/漫画) ───────────
            if legacy_page_files:
                print(f"\n[多页画集] 处理 {len(legacy_page_files)} 个在线画集文件...")
                for file_idx, (filename, playfile) in enumerate(legacy_page_files, 1):
                    pages = playfile.files.get("page", [])
                    print(f"  [{file_idx}/{len(legacy_page_files)}] {filename} ({len(pages)} 页)")
                    page_dir = os.path.join(
                        download_dir,
                        f"pages_{os.path.splitext(os.path.basename(filename))[0]}"
                    )
                    try:
                        for page_num, page_info in enumerate(pages):
                            print(f"    下载页面 {page_num + 1}/{len(pages)}...", end="\r")
                            # 伪造一个 type="image" 的 PlayFile 激活 download_playfile 解扰
                            mock_pf = _AsyncPlayFile(
                                length=page_info.get("optimized", {}).get("length", 0),
                                type="image", 
                                files=page_info,
                                hashname=playfile.hashname
                            )
                            # 从原始文件名中提取正确的后缀（比如服务端可能是 .webp，强转 .jpg 会导致 Pillow keep 报错）
                            orig_name = page_info.get("optimized", {}).get("name", "")
                            ext = os.path.splitext(orig_name)[1] if orig_name else ".webp"
                            # 如果无法获取后缀且强行用 .jpg 可能会错，所以兜底使用 .webp
                            dest = os.path.join(page_dir, f"{page_num + 1:04d}{ext}")
                            await self.play_api.download_playfile(
                                token, mock_pf, dest,
                                mkdir=True, force=True, descramble=True, quality=100
                            )
                        print(f"    ✓ 完成 {len(pages)} 页" + " "*10)
                        downloaded_count += 1
                    except Exception as e:
                        self.logger.error(f"多页文件下载失败：{filename} - {e}")
                        print(f"\n    ✗ 下载失败：{e}")

            # ─── 4. 单一文件（直接下载） ─────────────────────────────────
            if direct_files:
                print(f"\n[单一文件] 下载 {len(direct_files)} 个文件...")
                for file_idx, (filename, playfile) in enumerate(direct_files, 1):
                    has_crypt = bool(playfile.files.get("optimized", {}).get("crypt"))
                    crypt_tag = "加密" if has_crypt else "普通"
                    print(
                        f"  [{file_idx}/{len(direct_files)}] {filename} (type={playfile.type}, {crypt_tag})",
                        end="\r"
                    )
                    is_epub_any = getattr(playfile, "is_epub_fixed", False) or getattr(playfile, "is_epub_reflowable", False)
                    if hasattr(playfile, "is_ebook") and not playfile.is_ebook and not is_epub_any and playfile.type == "image":
                        dest_dir = os.path.join(download_dir, "images")
                    else:
                        dest_dir = download_dir
                    
                    dest = os.path.join(dest_dir, filename)
                    try:
                        await self.play_api.download_playfile(
                            token, playfile, dest, mkdir=True, force=True, descramble=True, quality=100
                        )
                        self.logger.debug(f"单一文件下载完成：{filename}")
                        downloaded_count += 1
                    except Exception as e:
                        self.logger.error(f"单一下载失败：{filename} - {e}")
                        print(f"\n    ✗ {filename} 下载失败：{e}")
                print(f"    ✓ 完成 {len(direct_files)} 个单一下载文件" + " "*10)

            print(f"\n下载完成！成功下载 {downloaded_count}/{len(all_files)} 个文件")
            print(f"保存位置：{os.path.abspath(download_dir)}")
            return True

        except Exception as e:
            print(f"下载失败：{str(e)}")
            self.logger.error(f"download_work 异常：{str(e)}", exc_info=True)
            return False
    
    async def run(self):
        """主运行逻辑"""
        try:
            # 登录
            if not await self.login():
                return
            
            # 获取作品列表
            books = await self.get_purchased_books()
            if not books:
                print("无法获取作品列表，程序退出")
                return
            
            # 主循环
            current_page = 1
            while True:
                page_info = self.display_books(page=current_page)
                action_type, value = self.get_user_choice(page_info)
                
                if action_type == "exit":
                    print("感谢使用 DLsite 下载器！")
                    break
                elif action_type == "download":
                    await self.download_work(value)
                    
                    # 询问是否继续
                    continue_choice = input("\n是否继续浏览作品？(y/n)：").strip().lower()
                    if continue_choice not in ['y', 'yes', '是']:
                        print("感谢使用 DLsite 下载器！")
                        break
                elif action_type in ["next_page", "prev_page", "goto_page"]:
                    current_page = value
                    continue  # 直接显示新页面，不询问
                elif action_type == "search":
                    found_count = self.search_works(value)
                    if found_count > 0:
                        print(f"找到 {found_count} 个匹配的作品")
                        current_page = 1  # 重置到第一页
                    else:
                        print("没有找到匹配的作品")
                        self.search_mode = False
                    continue
                elif action_type == "reset_search":
                    self.search_mode = False
                    self.filtered_works = []
                    current_page = 1
                    print("已退出搜索模式")
                    continue
        
        finally:
            # 清理资源
            if self.play_api:
                await self.play_api.close()


async def main():
    """程序入口点"""
    downloader = DLsiteDownloader()
    await downloader.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\n程序已被用户中断")
    except Exception as e:
        print(f"\n程序运行出错：{str(e)}")
        sys.exit(1)
