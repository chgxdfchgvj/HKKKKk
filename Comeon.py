import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import multiprocessing
import os
import sys
import time
import random
import glob
import json
import re
import pdfplumber

# 导入截图处理需要的库
from PIL import Image
from io import BytesIO

# 导入图像处理与OCR库
import cv2
import numpy as np
import ddddocr

# 导入 undetected_chromedriver 以规避高强度指纹检测
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys

# 防止 PyInstaller -w (无黑框模式) 打包后因 stdout/stderr 为 None 导致第三方库写入报错
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

PROXY_LIST = [
    "不使用代理",
    "192.168.1.216:25378",
    "192.168.1.233:25378",
    "192.168.1.210:8118"
]


def get_base_dir():
    """获取脚本或打包成 exe 后的程序所在根目录"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def find_local_driver(base_dir):
    """优先在程序根目录及 chrom / chrome 文件夹内查找本地 chromedriver.exe"""
    candidate_paths = [
        os.path.join(base_dir, "chromedriver.exe"),
        os.path.join(base_dir, "chrom", "chromedriver.exe"),
        os.path.join(base_dir, "chrome", "chromedriver.exe"),
    ]
    for p in candidate_paths:
        if os.path.isfile(p):
            return p
    return None


class TaxInvoiceScraperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("发票查验自动化助手 (高级配置版)")
        self.root.geometry("620x490")

        self.base_dir = get_base_dir()
        self.input_folder = tk.StringVar()
        self.save_folder = tk.StringVar()
        self.selected_proxy = tk.StringVar(value=PROXY_LIST[0])
        self.orientation_mode = tk.StringVar(value="横向 (默认)")
        self.speed_mode = tk.StringVar(value="正常速度")
        self.is_running = False
        self.driver = None

        self.captcha_click_count = 0

        self.setup_ui()
        self.init_ocr()

    def setup_ui(self):
        frame_folder = tk.Frame(self.root)
        frame_folder.pack(pady=5, fill=tk.X, padx=20)
        tk.Label(frame_folder, text="读取目录:").pack(side=tk.LEFT)
        tk.Entry(frame_folder, textvariable=self.input_folder, width=35, state="readonly").pack(side=tk.LEFT, padx=10)
        tk.Button(frame_folder, text="📁 浏览", command=self.choose_folder).pack(side=tk.LEFT)

        frame_save = tk.Frame(self.root)
        frame_save.pack(pady=5, fill=tk.X, padx=20)
        tk.Label(frame_save, text="保存目录:").pack(side=tk.LEFT)
        tk.Entry(frame_save, textvariable=self.save_folder, width=35, state="readonly").pack(side=tk.LEFT, padx=10)
        tk.Button(frame_save, text="📁 浏览", command=self.choose_save_folder).pack(side=tk.LEFT)

        frame_settings = tk.Frame(self.root)
        frame_settings.pack(pady=10, fill=tk.X, padx=20)

        tk.Label(frame_settings, text="代理:").grid(row=0, column=0, padx=(0, 5), pady=5, sticky="e")
        ttk.Combobox(frame_settings, textvariable=self.selected_proxy, values=PROXY_LIST, state="readonly",
                     width=16).grid(row=0, column=1, padx=5)

        tk.Label(frame_settings, text="方向:").grid(row=0, column=2, padx=(15, 5), pady=5, sticky="e")
        ttk.Combobox(frame_settings, textvariable=self.orientation_mode, values=["横向 (默认)", "纵向"],
                     state="readonly", width=12).grid(row=0, column=3, padx=5)

        tk.Label(frame_settings, text="模式:").grid(row=0, column=4, padx=(15, 5), pady=5, sticky="e")
        ttk.Combobox(frame_settings, textvariable=self.speed_mode, values=["正常速度", "减速运行", "稳定模式"],
                     state="readonly",
                     width=10).grid(row=0, column=5, padx=5)

        frame_controls = tk.Frame(self.root)
        frame_controls.pack(pady=10)

        self.btn_start = tk.Button(frame_controls, text="▶ 开始自动化", command=self.start_task, bg="#4CAF50",
                                   fg="white", font=("微软雅黑", 10, "bold"))
        self.btn_start.pack(side=tk.LEFT, padx=15)

        self.btn_stop = tk.Button(frame_controls, text="⏹ 停止", command=self.stop_task, state=tk.DISABLED,
                                  bg="#f44336", fg="white", font=("微软雅黑", 10, "bold"))
        self.btn_stop.pack(side=tk.LEFT, padx=15)

        tk.Label(self.root, text="运行日志:").pack(anchor=tk.W, padx=20)
        self.log_text = tk.Text(self.root, height=13, width=75, bg="#f8f9fa", font=("Consolas", 9))
        self.log_text.pack(padx=20, pady=5)

    def log(self, message):
        current_time_str = time.strftime('%H:%M:%S')
        log_str = f"[{current_time_str}] {message}\n"

        self.log_text.insert(tk.END, log_str)
        self.log_text.see(tk.END)
        self.root.update_idletasks()

        try:
            log_file_path = os.path.join(self.base_dir, "app_run_log.txt")
            with open(log_file_path, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
        except Exception:
            pass

    def init_ocr(self):
        self.log("正在后台加载 ddddocr 模型，请稍候...")
        threading.Thread(target=self._load_ocr, daemon=True).start()

    def _load_ocr(self):
        try:
            self.ocr = ddddocr.DdddOcr(show_ad=False)
        except TypeError:
            self.ocr = ddddocr.DdddOcr()
        self.log("ddddocr 模型加载完成！")

    def choose_folder(self):
        folder = filedialog.askdirectory(title="选择包含发票 PDF 的文件夹")
        if folder:
            self.input_folder.set(folder)

    def choose_save_folder(self):
        folder = filedialog.askdirectory(title="选择验证后发票保存的文件夹")
        if folder:
            self.save_folder.set(folder)

    def start_task(self):
        if not hasattr(self, 'ocr'):
            messagebox.showwarning("提示", "OCR模型正在加载中，请稍等几秒钟再试！")
            return

        folder = self.input_folder.get()
        if not folder:
            messagebox.showwarning("提示", "请先选择读取文件夹！")
            return

        self.res_dir = os.path.abspath(self.save_folder.get()) if self.save_folder.get() else ""
        if not self.res_dir:
            messagebox.showwarning("提示", "请先选择保存目录！")
            return

        pdf_files = glob.glob(os.path.join(folder, "*.pdf"))
        pdf_files_upper = glob.glob(os.path.join(folder, "*.PDF"))
        target_files = sorted(list(set(pdf_files + pdf_files_upper)))

        if not target_files:
            messagebox.showwarning("提示", "所选读取文件夹中没有找到 PDF 文件！")
            return

        self.is_running = True
        self.btn_start.config(state=tk.DISABLED)
        self.btn_stop.config(state=tk.NORMAL)

        self.log(f"总计找到 {len(target_files)} 个 PDF 文件，准备核对断点状态...")

        self.img_dir = os.path.join(self.base_dir, "img")
        os.makedirs(self.img_dir, exist_ok=True)
        os.makedirs(self.res_dir, exist_ok=True)

        threading.Thread(target=self.run_automation, args=(target_files,), daemon=True).start()

    def stop_task(self):
        self.is_running = False
        self.log("正在停止任务...")
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
        self.btn_start.config(state=tk.NORMAL)
        self.btn_stop.config(state=tk.DISABLED)

    def simulate_human_delay(self, min_sec=1.0, max_sec=3.0):
        if self.speed_mode.get() in ["减速运行", "稳定模式"]:
            min_sec = min_sec * 1.15
            max_sec = max_sec * 1.20
        time.sleep(random.uniform(min_sec, max_sec))

    def check_stable_mode_limit(self):
        if self.speed_mode.get() != "稳定模式":
            return
        self.captcha_click_count += 1
        if self.captcha_click_count >= 15:
            self.log("⚠ 【稳定模式保护】获取/点击验证码已达 15 次，主动休眠 30 秒防拦截...")
            for _ in range(30):
                if not self.is_running:
                    return
                time.sleep(1)
            self.captcha_click_count = 0
            self.log("✅ 30 秒强制冷却完毕，继续运行。")

    def init_browser(self):
        options = uc.ChromeOptions()
        proxy = self.selected_proxy.get()
        if proxy != "不使用代理":
            self.log(f"配置代理: {proxy}")
            options.add_argument(f'--proxy-server=http://{proxy}')

        options.add_argument('--disable-blink-features=AutomationControlled')
        options.add_argument('--disable-popup-blocking')
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--ignore-certificate-errors')
        options.add_argument('--ignore-ssl-errors')
        options.add_argument('--kiosk-printing')

        is_landscape = True if "横向" in self.orientation_mode.get() else False

        app_state = {
            "recentDestinations": [{"id": "Save as PDF", "origin": "local", "account": ""}],
            "selectedDestinationId": "Save as PDF",
            "version": 2,
            "isLandscapeEnabled": is_landscape,
            "marginsType": 0,
            "isHeaderFooterEnabled": True,
            "isCssBackgroundEnabled": True
        }
        prefs = {
            'printing.print_preview_sticky_settings.appState': json.dumps(app_state),
            'savefile.default_directory': self.res_dir,
            'download.default_directory': self.res_dir
        }
        options.add_experimental_option('prefs', prefs)

        # 启动前将最新的保存路径与横纵向配置同步写入 chrome_profile/Default/Preferences
        profile_path = os.path.join(self.base_dir, "chrome_profile")
        default_dir = os.path.join(profile_path, "Default")
        os.makedirs(default_dir, exist_ok=True)
        pref_file = os.path.join(default_dir, "Preferences")

        p_data = {}
        if os.path.exists(pref_file):
            try:
                with open(pref_file, "r", encoding="utf-8") as f:
                    p_data = json.load(f)
            except Exception:
                p_data = {}

        try:
            p_data.setdefault("printing", {}).setdefault("print_preview_sticky_settings", {})[
                "appState"] = prefs['printing.print_preview_sticky_settings.appState']
            p_data.setdefault("savefile", {})["default_directory"] = self.res_dir
            p_data.setdefault("download", {})["default_directory"] = self.res_dir
            with open(pref_file, "w", encoding="utf-8") as f:
                json.dump(p_data, f, ensure_ascii=False)
        except Exception:
            pass

        options.add_argument(f"--user-data-dir={profile_path}")

        try:
            driver_path = find_local_driver(self.base_dir)
            if driver_path:
                self.log(f"🔍 检测到本地驱动，优先使用: {driver_path}")
                self.driver = uc.Chrome(options=options, driver_executable_path=driver_path)
            else:
                self.log("🌐 未检测到本地驱动，交由程序自动联网匹配当前 Chrome 版本...")
                self.driver = uc.Chrome(options=options)

            self.driver.set_page_load_timeout(30)
            self.driver.maximize_window()
            self.log(f"浏览器启动成功！(静默保存目录已就绪 | 方向: {self.orientation_mode.get()})")
            return True
        except Exception as e:
            self.log(f"浏览器启动失败: {str(e)}")
            return False

    def save_element_screenshot_by_crop(self, element, save_path):
        try:
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
            self.simulate_human_delay(0.8, 1.5)
            png = self.driver.get_screenshot_as_png()
            im = Image.open(BytesIO(png))
            rect = self.driver.execute_script("return arguments[0].getBoundingClientRect();", element)
            left = max(0, int(rect['left']))
            top = max(0, int(rect['top']))
            right = min(im.width, int(rect['right']))
            bottom = min(im.height, int(rect['bottom']))
            cropped_im = im.crop((left, top, right, bottom))
            cropped_im.save(save_path)
            return True
        except Exception as e:
            self.log(f"坐标裁剪截图失败: {e}")
            return False

    def process_color_mask(self, img_path, color):
        """兼容 exe 放置在中文路径下的颜色掩码提取"""
        try:
            raw_bytes = np.fromfile(img_path, dtype=np.uint8)
            cv_img = cv2.imdecode(raw_bytes, cv2.IMREAD_COLOR)
            if cv_img is None:
                raise ValueError("图片加载失败")

            hsv_img = cv2.cvtColor(cv_img, cv2.COLOR_BGR2HSV)
            if color == "blue":
                lower_bounds = np.array([100, 50, 50])
                upper_bounds = np.array([130, 255, 255])
                mask = cv2.inRange(hsv_img, lower_bounds, upper_bounds)
            elif color == "red":
                lower_red_1 = np.array([0, 50, 50])
                upper_red_1 = np.array([10, 255, 255])
                mask1 = cv2.inRange(hsv_img, lower_red_1, upper_red_1)
                lower_red_2 = np.array([170, 50, 50])
                upper_red_2 = np.array([180, 255, 255])
                mask2 = cv2.inRange(hsv_img, lower_red_2, upper_red_2)
                mask = cv2.bitwise_or(mask1, mask2)
            elif color == "yellow":
                lower_yellow = np.array([15, 50, 50])
                upper_yellow = np.array([40, 255, 255])
                mask = cv2.inRange(hsv_img, lower_yellow, upper_yellow)
            else:
                return img_path

            final_processed = cv2.bitwise_not(mask)
            processed_path = os.path.join(self.img_dir, f"yzm_processed_{color}.png")
            ok, encoded_buf = cv2.imencode(".png", final_processed)
            if not ok:
                raise ValueError("颜色掩码图像编码失败")
            encoded_buf.tofile(processed_path)
            return processed_path
        except Exception as e:
            self.log(f"颜色处理失败: {e}")
            return img_path

    def perform_ocr(self, img_path):
        try:
            with open(img_path, 'rb') as f:
                img_bytes = f.read()
            res = self.ocr.classification(img_bytes)
            return res
        except Exception as e:
            self.log(f"OCR识别错误: {e}")
            return ""

    def extract_invoice_info(self, file_path):
        """同步增强版解析：从 PDF 内容与文件名中提取发票号码、开票日期(YYYYMMDD)、价税合计"""
        raw_name = os.path.splitext(os.path.basename(file_path))[0]
        try:
            with pdfplumber.open(file_path) as pdf:
                raw_text = "\n".join(page.extract_text() or "" for page in pdf.pages)

            clean_text = re.sub(r"[ \t]+", "", raw_text)

            # 1. 提取发票号码（优先正文匹配，兜底从文件名提取纯数字，自动过滤 " (1)" 等后缀）
            no_match = re.search(r"发\s*票\s*号\s*码[:：]?\s*(\d{8,20})", clean_text)
            if no_match:
                invoice_no = no_match.group(1)
            else:
                fn_match = re.search(r"(\d{8,20})", raw_name)
                invoice_no = fn_match.group(1) if fn_match else raw_name

            # 2. 提取开票日期（优先带“开票日期”标签，兜底匹配模板分离后的独立日期）
            date_match = (
                re.search(r"开\s*票\s*日\s*期[:：]?\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", clean_text)
                or re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", clean_text)
            )
            invoice_date = (
                f"{date_match.group(1)}{int(date_match.group(2)):02d}{int(date_match.group(3)):02d}"
                if date_match else None
            )

            # 3. 提取价税合计（兼容正常同行、底板图层分离后的大写紧跟金额、以及取带货币符号最大金额兜底）
            total_amount = None
            m_label = re.search(r"[（(]小\s*写[）)]\s*[¥￥]?\s*(-?[\d,]+\.\d{2})", clean_text)
            m_upper = re.search(r"[零壹贰貳叁參肆伍陆陸柒捌玖拾佰仟万亿圆元角分整正]{2,}[¥￥]\s*(-?[\d,]+\.\d{2})", clean_text)
            if m_label:
                total_amount = m_label.group(1).replace(",", "")
            elif m_upper:
                total_amount = m_upper.group(1).replace(",", "")
            else:
                yen_amounts = re.findall(r"[¥￥]\s*(-?[\d,]+\.\d{2})", clean_text)
                if yen_amounts:
                    best = max(yen_amounts, key=lambda a: abs(float(a.replace(",", ""))))
                    total_amount = best.replace(",", "")

            if not (invoice_no and invoice_date and total_amount):
                self.log(
                    f"⚠️ 字段提取不全 ({os.path.basename(file_path)}) -> 号码:{invoice_no} | 日期:{invoice_date} | 金额:{total_amount}"
                )
                return None

            return invoice_no, invoice_date, total_amount
        except Exception as e:
            self.log(f"❌ 解析 PDF 失败 ({os.path.basename(file_path)}): {e}")
            return None

    def _clear_and_type(self, element, text):
        """清空并直接整段填入文本（类似粘贴效果，不逐字输入）"""
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        self.driver.execute_script("arguments[0].focus();", element)
        self.driver.execute_script("arguments[0].click();", element)
        element.send_keys(Keys.CONTROL, 'a')
        element.send_keys(Keys.BACKSPACE)
        element.send_keys(text)

    def _close_calendar_panel(self):
        """模拟真实鼠标点击页面空白处，触发前端框架关闭日历面板"""
        self.driver.execute_script("""
            ['mousedown', 'mouseup', 'click'].forEach(function(t) {
                document.body.dispatchEvent(new MouseEvent(t, {bubbles: true, cancelable: true, view: window}));
            });
        """)

    def fill_invoice_form(self, wait, invoice_no, invoice_date, total_amount):
        """将提取的发票信息直接填入网页表单"""
        # 1. 填写发票号码
        fphm_input = wait.until(EC.presence_of_element_located((
            By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[2]/div[2]/div/div[1]/div/input'
        )))
        self._clear_and_type(fphm_input, invoice_no)
        self.simulate_human_delay(0.2, 0.4)

        # 2. 填写开票日期
        kprq_input = wait.until(EC.presence_of_element_located((
            By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[3]/div[2]/div/div[1]/div/div/div/input'
        )))
        self._clear_and_type(kprq_input, invoice_date)
        kprq_input.send_keys(Keys.ENTER)
        time.sleep(0.2)
        self._close_calendar_panel()
        self.simulate_human_delay(0.3, 0.5)

        # 3. 填写价税合计
        jshj_input = wait.until(EC.presence_of_element_located((
            By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[4]/div[2]/div/div[1]/div/input'
        )))
        self._clear_and_type(jshj_input, total_amount)
        self.driver.execute_script("arguments[0].blur();", jshj_input)
        self.simulate_human_delay(0.4, 0.8)

        self.log(f"✅ 表单填写完成 -> 号码:{invoice_no} | 日期:{invoice_date} | 金额:{total_amount}")

    def run_automation(self, target_files):
        try:
            self.log("正在扫描保存目录，智能跳过已处理的文件...")
            existing_results = os.listdir(self.res_dir) if os.path.exists(self.res_dir) else []
            pending_files = []

            for file_path in target_files:
                base_name = os.path.basename(file_path)
                name, _ = os.path.splitext(base_name)
                already_processed = any(f.endswith(f"-验-{name}.pdf") for f in existing_results)

                if already_processed:
                    self.log(f"⏭️ 断点触发，跳过已处理: {base_name}")
                else:
                    pending_files.append(file_path)

            if not pending_files:
                self.log("🎉 当前文件夹内所有发票均已处理完毕，无需重复执行！")
                return

            self.log(f"过滤完成，即将开始处理剩余的 {len(pending_files)} 个文件。")
            self.captcha_click_count = 0

            if not self.init_browser():
                return

            wait = WebDriverWait(self.driver, 15)

            queue = [(f, 0) for f in pending_files]
            task_index = 0

            while queue:
                if not self.is_running:
                    break

                file_path, retry_count = queue.pop(0)
                task_index += 1

                try:
                    self.log(
                        f"--- 正在处理第 {task_index} 次任务 (剩余 {len(queue)}): {os.path.basename(file_path)} ---")

                    # ================== 1. 本地解析并直接填表 ==================
                    if not file_path.lower().endswith(".pdf"):
                        self.log(f"⚠️ 非 PDF 文件，跳过: {os.path.basename(file_path)}")
                        continue

                    parsed_info = self.extract_invoice_info(file_path)
                    if not parsed_info:
                        self.log(f"❌ 无法从 PDF 中提取完整信息（可能是扫描件或格式不符），跳过: {os.path.basename(file_path)}")
                        continue

                    invoice_no, invoice_date, total_amount = parsed_info

                    self.driver.get("https://inv-veri.chinatax.gov.cn/fpcygzfw/national-invoice-check")
                    self.simulate_human_delay(2.0, 4.0)

                    self.fill_invoice_form(wait, invoice_no, invoice_date, total_amount)
                    self.log("等待验证码生成或校验弹窗...")
                    self.simulate_human_delay(0.8, 1.5)

                    # ================== 2. 填表后异常侦听 ==================
                    skip_current_file = False
                    try:
                        for _ in range(4):
                            early_popups = self.driver.find_elements(By.XPATH, '//*[@id="popup_ok"]')
                            if early_popups and early_popups[0].is_displayed():
                                early_msg_elem = self.driver.find_elements(By.XPATH, '//*[@id="popup_message"]')
                                early_msg = early_msg_elem[0].text if early_msg_elem else "未知异常"

                                if "1分钟" in early_msg or "频繁" in early_msg:
                                    self.log(f"🕒 填表阶段触发风控: '{early_msg}'，静默等待 62 秒...")
                                    for _ in range(62):
                                        if not self.is_running:
                                            break
                                        time.sleep(1)
                                    self.driver.execute_script("arguments[0].click();", early_popups[0])

                                    if retry_count < 3:
                                        self.log("✅ 62秒等待结束，将当前发票移至队列尾部稍后重试...")
                                        queue.append((file_path, retry_count + 1))
                                    else:
                                        self.log(f"⚠️ {os.path.basename(file_path)} 连续重试超限，已彻底放弃。")

                                    skip_current_file = True
                                    break
                                else:
                                    self.log(f"⚠️ 拦截到真实异常: '{early_msg}'，点击确定并永久跳过...")
                                    self.driver.execute_script("arguments[0].click();", early_popups[0])
                                    self.simulate_human_delay(1.0, 1.5)
                                    skip_current_file = True
                                    break
                            time.sleep(0.5)
                    except Exception:
                        pass

                    if skip_current_file:
                        continue

                    # ================== 3. 验证码与查验循环 ==================
                    max_retries = 15
                    for attempt in range(max_retries):
                        if not self.is_running:
                            break
                        self.check_stable_mode_limit()
                        if attempt > 0:
                            self.log(f"第 {attempt + 1} 次验证码尝试...")

                        try:
                            time.sleep(0.5)
                            retry_popups = self.driver.find_elements(By.XPATH, '//*[@id="popup_ok"]')
                            if retry_popups and retry_popups[0].is_displayed():
                                retry_msg_elem = self.driver.find_elements(By.XPATH, '//*[@id="popup_message"]')
                                retry_msg = retry_msg_elem[0].text if retry_msg_elem else "未知提示"

                                if "1分钟" in retry_msg or "频繁" in retry_msg:
                                    self.log(f"🕒 刷新验证码触发风控: '{retry_msg}'，静默等待 62 秒...")
                                    for _ in range(62):
                                        if not self.is_running:
                                            break
                                        time.sleep(1)
                                    self.driver.execute_script("arguments[0].click();", retry_popups[0])
                                    self.log("✅ 62秒等待结束，已点掉频繁弹窗，继续获取验证码...")
                                    self.simulate_human_delay(1.0, 2.0)
                                else:
                                    self.log(f"⚠️ 发现遗留弹窗: '{retry_msg}'，直接点击清除...")
                                    self.driver.execute_script("arguments[0].click();", retry_popups[0])
                                    self.simulate_human_delay(0.5, 1.0)
                        except Exception:
                            pass

                        yzm_img_element = wait.until(EC.visibility_of_element_located((
                            By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[6]/div/div/div/a/img'
                        )))
                        yzminfo_element = wait.until(EC.presence_of_element_located((
                            By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[5]/div[2]/div/div[2]'
                        )))

                        self.simulate_human_delay(1.5, 2.5)
                        hint_text = yzminfo_element.text.strip()
                        if not hint_text:
                            hint_text = (yzminfo_element.get_attribute("textContent") or "").strip()
                        self.log(f"检测到提示文字: {hint_text}")

                        main_captcha_path = os.path.join(self.img_dir, "yzm_img.png")
                        if self.save_element_screenshot_by_crop(yzm_img_element, main_captcha_path):
                            target_img_path = main_captcha_path
                            if "红" in hint_text:
                                self.log("准备提取红色文字...")
                                target_img_path = self.process_color_mask(main_captcha_path, "red")
                            elif "蓝" in hint_text:
                                self.log("准备提取蓝色文字...")
                                target_img_path = self.process_color_mask(main_captcha_path, "blue")
                            elif "黄" in hint_text:
                                self.log("准备提取黄色文字...")
                                target_img_path = self.process_color_mask(main_captcha_path, "yellow")
                            else:
                                self.log("普通文本识别，跳过颜色提取。")

                            self.log("正在执行 OCR 识别...")
                            ocr_result = self.perform_ocr(target_img_path)
                            self.log(f"➡ 识别结果: {ocr_result}")

                            if ocr_result:
                                yzm_input = self.driver.find_element(
                                    By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[5]/div[2]/div/div[1]/div/input'
                                )
                                yzm_input.click()
                                time.sleep(0.1)
                                yzm_input.send_keys(Keys.CONTROL, 'a')
                                time.sleep(0.1)
                                yzm_input.send_keys(Keys.BACKSPACE)
                                time.sleep(0.1)
                                yzm_input.clear()

                                for char in ocr_result:
                                    yzm_input.send_keys(char)
                                    self.simulate_human_delay(0.1, 0.2)
                                self.log("✅ 验证码已填入，准备点击查验。")
                            else:
                                self.log("❌ OCR识别为空，正在点击图片刷新重试...")
                                self.driver.execute_script("arguments[0].click();", yzm_img_element)
                                self.simulate_human_delay(2.0, 3.0)
                                continue
                        else:
                            self.log("❌ 验证码截图失败，刷新重试...")
                            self.driver.execute_script("arguments[0].click();", yzm_img_element)
                            self.simulate_human_delay(2.0, 3.0)
                            continue

                        self.simulate_human_delay(0.5, 1.0)
                        checkfp_btn = self.driver.find_element(
                            By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[7]/div/div/button[1]/span'
                        )

                        self.driver.execute_script("arguments[0].click();", checkfp_btn)
                        self.log("已点击查验，等待网页响应...")

                        # ================== 4. 侦听响应结果 ==================
                        def _check_response_ready(d):
                            if any(el.is_displayed() for el in d.find_elements(By.XPATH, '//*[@id="print-btn"]')):
                                return True
                            if any(el.is_displayed() for el in d.find_elements(By.XPATH, '//*[@id="popup_ok"]')):
                                return True
                            for xp in ['/html/body/div[6]/div', '/html/body/div[7]/div', '/html/body/div[8]/div']:
                                for el in d.find_elements(By.XPATH, xp):
                                    if el.is_displayed() and any(
                                            k in el.text for k in ["验证码", "失败", "不对", "错误", "频繁"]):
                                        return True
                            return False

                        try:
                            WebDriverWait(self.driver, 15).until(_check_response_ready)
                        except Exception:
                            self.log("等待响应超时或未检测到明确状态，继续执行...")

                        new_error_popups = (
                            self.driver.find_elements(By.XPATH, '/html/body/div[7]/div')
                            or self.driver.find_elements(By.XPATH, '/html/body/div[8]/div')
                            or self.driver.find_elements(By.XPATH, '/html/body/div[6]/div')
                        )

                        if new_error_popups and new_error_popups[0].is_displayed():
                            msg = new_error_popups[0].text.strip()
                            if "验证码" in msg or "失败" in msg or "不对" in msg or "错误" in msg:
                                self.log(f"⚠ 捕获到顶部红色弹窗提示: {msg}")
                                self.log("验证码识别失败，正在点击图片刷新重试...")
                                try:
                                    yzm_img_element = self.driver.find_element(
                                        By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[6]/div/div/div/a/img'
                                    )
                                    self.driver.execute_script("arguments[0].click();", yzm_img_element)
                                    self.simulate_human_delay(2.0, 3.0)
                                except Exception as e:
                                    self.log(f"刷新验证码图片失败: {e}")
                                continue

                        # 通用弹窗侦听
                        popups = self.driver.find_elements(By.XPATH, '//*[@id="popup_ok"]')
                        if popups and popups[0].is_displayed():
                            msg_elem = self.driver.find_elements(By.XPATH, '//*[@id="popup_message"]')
                            msg = msg_elem[0].text if msg_elem else "未知提示"
                            self.log(f"⚠ 网页弹出提示: {msg}")

                            if "1分钟后再试" in msg or "频繁" in msg:
                                self.log("🕒 拦截到【频繁请求】限制弹窗，后台静默等待 62 秒...")
                                for _ in range(62):
                                    if not self.is_running:
                                        break
                                    time.sleep(1)
                                self.driver.execute_script("arguments[0].click();", popups[0])
                                self.log("✅ 62秒等待结束，已点击确定，继续操作...")
                                self.simulate_human_delay(1.0, 2.0)
                                continue

                            self.driver.execute_script("arguments[0].click();", popups[0])
                            self.simulate_human_delay(0.5, 1.0)

                            if "验证码" in msg:
                                self.log("验证码识别失败，正在点击图片刷新重试...")
                                try:
                                    yzm_img_element = self.driver.find_element(
                                        By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[6]/div/div/div/a/img'
                                    )
                                    self.driver.execute_script("arguments[0].click();", yzm_img_element)
                                    self.simulate_human_delay(2.0, 3.0)
                                except Exception:
                                    pass
                                continue
                            else:
                                self.log("检测到非验证码异常，正在刷新网页重新填写表单...")
                                self.driver.get("https://inv-veri.chinatax.gov.cn/fpcygzfw/national-invoice-check")
                                self.simulate_human_delay(2.0, 4.0)
                                try:
                                    self.fill_invoice_form(wait, invoice_no, invoice_date, total_amount)
                                    self.log("重新填表完成，等待验证码生成...")
                                    self.simulate_human_delay(1.5, 2.5)
                                except Exception as e:
                                    self.log(f"重新填表时发生错误: {e}")
                                continue

                        # ================== 5. 处理查验成功并打印保存 ==================
                        print_btns = self.driver.find_elements(By.XPATH, '//*[@id="print-btn"]')
                        if print_btns:
                            self.log("✅ 查验成功！已找到打印按钮，准备触发原生静默打印保存...")
                            self.simulate_human_delay(1.5, 2.5)

                            is_saved = self._execute_print_and_save(file_path, print_btns[0])
                            if is_saved:
                                break
                            else:
                                raise Exception("静默打印未生成文件，主动抛出异常交由重试机制处理")
                        else:
                            self.log("⚠ 未获取到查验结果 (可能是验证码识别错误)，自动刷新验证码重试...")
                            try:
                                yzm_img_element = self.driver.find_element(
                                    By.XPATH, '/html/body/div[1]/div[2]/div/div[1]/div[1]/div[3]/form/div[6]/div/div/div/a/img'
                                )
                                self.driver.execute_script("arguments[0].click();", yzm_img_element)
                                self.simulate_human_delay(2.0, 3.0)
                            except Exception:
                                pass
                            continue

                    self.simulate_human_delay(1.0, 2.0)

                except Exception as inner_e:
                    self.log(f"❌ 捕获到网页异常/加载超时: {str(inner_e)[:100]}...")
                    if retry_count < 3:
                        self.log(f"➡ 强制休眠 30 秒防封，随后将该文件移至队列尾部 (当前重试 {retry_count + 1}/3)...")
                        for _ in range(30):
                            if not self.is_running:
                                break
                            time.sleep(1)
                        queue.append((file_path, retry_count + 1))
                    else:
                        self.log(f"⚠️ {os.path.basename(file_path)} 连续 3 次处理失败，已永久放弃该文件。")
                    continue

            self.log("🎉 所有文件处理完毕！")

        except Exception as e:
            self.log(f"运行发生致命级错误: {str(e)}")
        finally:
            self.stop_task()

    def _execute_print_and_save(self, file_path, print_btn_element):
        files_before = set(os.listdir(self.res_dir))
        base_name = os.path.basename(file_path)
        name, _ = os.path.splitext(base_name)
        current_time = time.strftime("%Y%m%d%H%M%S")
        new_filename = f"{current_time}-验-{name}.pdf"
        save_path = os.path.abspath(os.path.join(self.res_dir, new_filename))

        css_orientation = "landscape" if "横向" in self.orientation_mode.get() else "portrait"

        try:
            # 同步向国税网点击打印后动态生成的打印 iframe (Document) 注入纸张方向与居中防裁切样式
            self.driver.execute_script("""
                (function(orient) {
                    var cssText = '@media print { ' +
                        '@page { size: A4 ' + orient + ' !important; } ' +
                        'body { margin: 6px !important; padding: 0 !important; } ' +
                        'body > div { margin-left: auto !important; margin-right: auto !important; padding-left: 0 !important; padding-right: 0 !important; } ' +
                        '* { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; } ' +
                    '}';

                    function injectDoc(doc) {
                        try {
                            if (!doc) return;
                            var target = doc.head || doc.documentElement || doc.body;
                            if (!target) return;
                            var old = doc.getElementById('__custom_print_fix_style__');
                            if (old && old.parentNode) old.parentNode.removeChild(old);
                            var st = doc.createElement('style');
                            st.id = '__custom_print_fix_style__';
                            st.type = 'text/css';
                            st.appendChild(doc.createTextNode(cssText));
                            target.appendChild(st);
                        } catch (e) {}
                    }

                    function hookWin(win) {
                        try {
                            if (!win) return;
                            if (win.document) injectDoc(win.document);
                            win.addEventListener('beforeprint', function() {
                                injectDoc(win.document);
                            }, true);
                        } catch (e) {}
                    }

                    window.__hookPrintWindow = hookWin;
                    window.__hookPrintIframe = function(iframe) {
                        try {
                            if (iframe.contentWindow) hookWin(iframe.contentWindow);
                            iframe.addEventListener('load', function() {
                                try { hookWin(this.contentWindow); } catch (e) {}
                            });
                        } catch (e) {}
                    };

                    hookWin(window);
                    var frames = document.querySelectorAll('iframe');
                    for (var i = 0; i < frames.length; i++) {
                        window.__hookPrintIframe(frames[i]);
                    }

                    if (!window.__origAppendChildHooked) {
                        window.__origAppendChildHooked = true;
                        var origAppend = Node.prototype.appendChild;
                        Node.prototype.appendChild = function(child) {
                            var res = origAppend.apply(this, arguments);
                            try {
                                if (child && child.tagName === 'IFRAME' && window.__hookPrintIframe) {
                                    window.__hookPrintIframe(child);
                                }
                            } catch (e) {}
                            return res;
                        };
                    }

                    if (!window.__origWindowOpenHooked) {
                        window.__origWindowOpenHooked = true;
                        var origOpen = window.open;
                        window.open = function() {
                            var win = origOpen.apply(this, arguments);
                            try {
                                if (win && window.__hookPrintWindow) window.__hookPrintWindow(win);
                            } catch (e) {}
                            return win;
                        };
                    }
                })(arguments[0]);
            """, css_orientation)
            self.log("等待发票组件(印章/底纹)渲染...")
            time.sleep(2.0)
            self.driver.execute_script("arguments[0].click();", print_btn_element)
        except Exception:
            self.log("⚠ 触发打印时断开连接(Chrome静默打印常见现象)，不影响后台下载，尝试继续侦听...")

        self.log("正在后台静默下载并更名...")

        success_flag = False
        for _ in range(20):
            time.sleep(1)
            files_after = set(os.listdir(self.res_dir))
            new_files = files_after - files_before

            if new_files:
                for nf in new_files:
                    if nf.lower().endswith(".pdf"):
                        old_path = os.path.join(self.res_dir, nf)
                        if not os.path.exists(old_path) or os.path.getsize(old_path) == 0:
                            continue

                        if nf != new_filename:
                            rename_success = False
                            for _ in range(10):
                                try:
                                    os.rename(old_path, save_path)
                                    self.log(f"✅ 检测到新文件并成功更名: {new_filename}")
                                    rename_success = True
                                    break
                                except PermissionError:
                                    time.sleep(1)
                                except Exception as e:
                                    self.log(f"❌ 更名过程中发生其他错误: {e}")
                                    break

                            if rename_success:
                                success_flag = True
                                break
                            else:
                                self.log(f"❌ 经过多次尝试，更名依然失败: {nf}")
                        else:
                            self.log(f"✅ 文件已按正确名称保存: {nf}")
                            success_flag = True
                            break
            if success_flag:
                break

        if not success_flag:
            self.log("⚠️ 侦听超时，未检测到新生成的 PDF 文件。")
        else:
            self.simulate_human_delay(1.5, 2.5)
            self.log(f"🎉 成功！文件已静默保存至: {save_path}")

        try:
            handles = self.driver.window_handles
            if len(handles) > 1:
                self.driver.switch_to.window(handles[-1])
                self.driver.close()
                self.driver.switch_to.window(handles[0])
        except Exception:
            pass

        return success_flag


if __name__ == "__main__":
    multiprocessing.freeze_support()
    root = tk.Tk()
    app = TaxInvoiceScraperApp(root)
    root.mainloop()