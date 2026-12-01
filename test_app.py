import streamlit as st
import sqlite3
import random
import os
import logging
import pandas as pd
import time
import base64
import requests
import csv
import io
from datetime import datetime, timezone, timedelta
import streamlit.components.v1 as components

# ---------------------------------------------------------
# 1. 基本設定・UI統一設定
# ---------------------------------------------------------
st.set_page_config(page_title="FE-AI Tutor | 事前・事後テスト", page_icon="📝", layout="wide")

st.markdown("""
<meta name="google" content="notranslate">
<style>
    html, body, [class*="css"], .stApp {
        translate: no !important;
    }
</style>
""", unsafe_allow_html=True)

DB_FILE = "fe_study.db"
LOG_FILE = "test_app.log"
TEST_LIMIT_SECONDS = 7 * 60  # 制限時間：7分（420秒）

# 分野ごとの出題数（計10問固定）
CATEGORY_QUOTAS = [
    ("コンピュータ構成要素", 2),
    ("セキュリティ", 2),
    ("ネットワーク", 1),
    ("データベース", 2),
    ("ソフトウェア", 1),
    ("システム開発技術", 1),
    ("企業活動", 1),
]

class GitHubLogHandler(logging.Handler):
    """ログが発生するたびにGitHubリポジトリ上のファイルへ追記するハンドラ"""
    def emit(self, record):
        log_entry = self.format(record) + "\n"
        try:
            token = st.secrets["GITHUB_TOKEN"]
            repo = st.secrets["GITHUB_REPO"]
            branch = st.secrets.get("GITHUB_BRANCH", "test")
            path = st.secrets.get("LOG_FILE_PATH", "test_app.log")
        except Exception:
            return

        url = f"https://api.github.com/repos/{repo}/contents/{path}"
        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json"
        }

        try:
            res = requests.get(url, headers=headers, params={"ref": branch}, timeout=5)
            if res.status_code == 200:
                data = res.json()
                sha = data["sha"]
                current_content = base64.b64decode(data["content"]).decode("utf-8")
            else:
                sha = None
                current_content = ""

            new_content = current_content + log_entry
            encoded_content = base64.b64encode(new_content.encode("utf-8")).decode("utf-8")

            payload = {
                "message": "Update test_app.log from Streamlit",
                "content": encoded_content,
                "branch": branch
            }
            if sha:
                payload["sha"] = sha

            requests.put(url, headers=headers, json=payload, timeout=5)
        except Exception:
            pass

def append_csv_to_github(filename, rows_list, header_list):
    """テスト結果や詳細解答履歴をGitHub上のCSVファイルに追記する関数"""
    try:
        token = st.secrets["GITHUB_TOKEN"]
        repo = st.secrets["GITHUB_REPO"]
        branch = st.secrets.get("GITHUB_BRANCH", "test")
    except Exception:
        return

    url = f"https://api.github.com/repos/{repo}/contents/{filename}"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }

    try:
        res = requests.get(url, headers=headers, params={"ref": branch}, timeout=5)
        output = io.StringIO()
        writer = csv.writer(output)

        if res.status_code == 200:
            data = res.json()
            sha = data["sha"]
            current_content = base64.b64decode(data["content"]).decode("utf-8-sig")
            if current_content and not current_content.endswith("\n"):
                current_content += "\n"
        else:
            sha = None
            writer.writerow(header_list)
            current_content = output.getvalue()
            output = io.StringIO()
            writer = csv.writer(output)

        for row in rows_list:
            writer.writerow(row)

        new_content = current_content + output.getvalue()
        encoded_content = base64.b64encode(new_content.encode("utf-8-sig")).decode("utf-8")

        payload = {
            "message": f"Update {filename} from Streamlit",
            "content": encoded_content,
            "branch": branch
        }
        if sha:
            payload["sha"] = sha

        requests.put(url, headers=headers, json=payload, timeout=5)
    except Exception:
        pass

def setup_logger():
    logger = logging.getLogger("FE_TEST_LOGGER")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        jst = timezone(timedelta(hours=9))
        formatter = logging.Formatter('[%(asctime)s] [%(levelname)s]: %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
        formatter.converter = lambda *args: datetime.now(jst).timetuple()

        fh = logging.FileHandler(LOG_FILE, encoding='utf-8')
        fh.setFormatter(formatter)
        logger.addHandler(fh)

        gh = GitHubLogHandler()
        gh.setFormatter(formatter)
        logger.addHandler(gh)
    return logger

logger = setup_logger()

def get_db():
    return sqlite3.connect(DB_FILE)

# ---------------------------------------------------------
# 2. テスト用テーブルの初期化＆全70問の問題データ登録
# ---------------------------------------------------------
@st.cache_resource
def init_and_setup_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("DROP TABLE IF EXISTS questions")
    cur.execute("DROP TABLE IF EXISTS terms")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        term_name TEXT,
        sub_category TEXT,
        question_text TEXT,
        choice_a TEXT,
        choice_b TEXT,
        choice_c TEXT,
        choice_d TEXT,
        correct_ans TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS test_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT,
        test_type TEXT,
        question_id INTEGER,
        term_name TEXT,
        sub_category TEXT,
        selected_choice TEXT,
        correct_ans TEXT,
        is_correct INTEGER,
        answered_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS test_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT,
        test_type TEXT,
        score INTEGER,
        total_questions INTEGER,
        accuracy_rate REAL,
        completed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(user_id, test_type)
    )
    """)

    # 全7分野・計70問の問題プール
    all_questions_data = [
        # =================================================
        # 1. コンピュータ構成要素（12問）
        # =================================================
        ("BLE", "コンピュータ構成要素",
         "IoTで用いられる無線通信技術であり、近距離のIT機器同士が通信する無線PAN(Personal Area Network)と呼ばれるネットワークに利用されるものはどれか。",
         "BLE(Bluetooth Low Energy)", "LTE(Long Term Evolution)", "PLC(Power Line Communication)", "PPP(Point-to-Point Protocol)", "ア"),
        ("BLE", "コンピュータ構成要素",
         "Bluetoothの説明として、適切なものはどれか。",
         "一台のホストは最大127台のデバイスに接続することができる。",
         "規格では、1,000m以上離れた場所でも通信可能であると定められている。",
         "通信方向に指向性があるので、接続対象の機器同士を向かい合わせて通信を行う。",
         "免許不要の2.4GHz帯の電波を利用して通信する。", "エ"),
        ("CISC", "コンピュータ構成要素",
         "CISCの特徴に関する記述として、適切なものはどれか。",
         "固定小数点命令、10進演算命令などの命令群が用意されている。",
         "命令セットが単純化されているので、ワイヤードロジックでの実現が比較的容易である。",
         "命令長が固定であり、命令デコードの論理が簡単である。",
         "メモリ参照命令をロード及びストア命令に限定している。", "ア"),
        ("CISC", "コンピュータ構成要素",
         "命令の構成に関する記述のうち、適切なものはどれか。",
         "オペランドの個数は、その命令で指定する主記憶の番地の個数と等しい。",
         "コンピュータの種類によって命令語の長さは異なるが、一つのコンピュータでは、命令語の長さは必ず一定である。",
         "命令語長が長いコンピュータほど、命令の種類も多くなる。",
         "命令は、命令コードとオペランドで構成される。ただし、命令の種類によっては、オペランドがないものもある。", "エ"),
        ("FLOPS", "コンピュータ構成要素",
         "性能評価指標として用いられるSPECintに関する記述として、適切なものはどれか。",
         "1秒間に実行可能な浮動小数点演算回数であり、主に科学技術計算の性能尺度として用いられるが、超並列コンピュータの評価指標としても用いられる。",
         "1秒間の平均命令実行回数であり、一般的には、設計法、構成部品で評価結果が異なる。同一コンピュータメーカー、同一アーキテクチャのコンピュータシステム間のCPU性能比較に用いられる。",
         "OLTPシステムを対象としており、CPU性能だけでなく、磁気ディスク装置の入出力やDBMSの性能まで含めた評価が可能である。",
         "整数演算を実行する幾つかのベンチマークから得られ、CPU、メモリシステム、コンパイラのコード生成の性能を評価するために使われる。", "エ"),
        ("IrDA", "コンピュータ構成要素",
         "携帯電話同士でアドレス帳などのデータ交換を行う場合に使用される、赤外線を用いるデータ転送の規格はどれか。",
         "IEEE1394", "IrDA", "PIAFS", "RS-232C", "イ"),
        ("MIMD", "コンピュータ構成要素",
         "1つの命令で複数のデータに対して同じ処理を並列に行うので、マルチメディア系の処理に適しているのはどれか。",
         "MIMD", "MISD", "SIMD", "SISD", "ウ"),
        ("MIPS", "コンピュータ構成要素",
         "50MIPSのプロセッサの平均命令実行時間は幾らか。",
         "20ナノ秒", "50ナノ秒", "2マイクロ秒", "5マイクロ秒", "ア"),
        ("ROM", "コンピュータ構成要素",
         "組込みシステムのプログラムを格納するメモリとして、マスクROMを使用するメリットはどれか。",
         "紫外線照射で内容を消去することによって、メモリ部品を再利用することができる。",
         "出荷後のプログラムの不正な書き換えを防ぐことができる。",
         "製品の量産後にシリアル番号などの個体識別データを書き込むことができる。",
         "動作中に主記憶が不足した場合、補助記憶として使用することができる。", "イ"),
        ("ROM", "コンピュータ構成要素",
         "コンピュータの電源投入時に最初に実行されるプログラムの格納に適しているものはどれか。ここで、主記憶のバッテリバックアップはしないものとする。",
         "DRAM", "HDD", "ROM", "SRAM", "ウ"),
        ("ROM", "コンピュータ構成要素",
         "電気信号によってデータの書換え、消去が可能なメモリであり、電源を切っても内容を保持できるものはどれか。",
         "DRAM", "SRAM", "フラッシュメモリ", "マスクROM", "ウ"),
        ("USB", "コンピュータ構成要素",
         "USBの説明はどれか。",
         "PCに内蔵されるCD-ROM装置、DVD装置などを接続するためのパラレルインタフェースである。",
         "磁気ディスク、プリンターなどをデイジーチェーンで接続するパラレルインタフェースである。",
         "ハブを介してツリー状に機器を接続できるシリアルインタフェースである。",
         "プリンターなどに赤外線を使ってデータを転送するシリアルインタフェースである。", "ウ"),

        # =================================================
        # 2. ソフトウェア（11問）
        # =================================================
        ("API", "ソフトウェア",
         "OSにおけるAPI(Application Program Interface)の説明として、適切なものはどれか。",
         "アプリケーションがハードウェアを直接操作して、各種機能を実現するための仕組みである。",
         "アプリケーションから、OSが用意する各種機能を利用するための仕組みである。",
         "複数のアプリケーション間でネットワークを介して通信する仕組みである。",
         "利用者の利便性を図るために、各アプリケーションのメニュー項目を統一する仕組みである。", "イ"),
        ("Administrator", "ソフトウェア",
         "データベース管理者の職務に関する記述として、適切なものはどれか。",
         "与えられたデータベースの外部スキーマからアプリケーションの作成を行う。",
         "機能、性能、操作性などについて、納入されたアプリケーションが発注者の要求仕様を満たしているかどうかの、受入検査を行う。",
         "データベースの設計、保守、運用の監視、障害からの回復などを行う。",
         "データベースを利用したシステム開発において、与えられた開発要員、資源の最適配置を行い、システムが効率よく開発されるよう管理する。", "ウ"),
        ("Apache Tomcat", "ソフトウェア",
         "ソフトウェアの統合開発環境として提供されているOSSはどれか。",
         "Apache Tomcat", "Eclipse", "GCC", "Linux", "イ"),
        ("DBMS", "ソフトウェア",
         "DBMSが提供する機能のうち、データ機密保護を実現する手段はどれか。",
         "一連の処理を論理的単位としてまとめたトランザクションを管理する。",
         "データに対するユーザーのアクセス権限を管理する。",
         "データを更新するときに参照制約をチェックする。",
         "データを更新する前に専有ロックをかける。", "イ"),
        ("DLL", "ソフトウェア",
         "動的リンクライブラリ(DLL)の特徴として、適切なものはどれか。",
         "アプリケーションがメモリにロードされるときに、同時にリンカによって組み込まれる。",
         "アプリケーションの実行中に、必要になったときにOSによって連係される。",
         "コンパイル時に、コンパイラによってアプリケーションに組み込まれる。",
         "コンパイルの前に、プリコンパイラによってアプリケーションに組み込まれる。", "イ"),
        ("FIFO", "ソフトウェア",
         "仮想記憶におけるページ置換えアルゴリズムとしてFIFO方式を採用する。主記憶のページ枠が3で、プログラムが参照するページ番号の順序が、4→3→2→1→3→5→2のとき、ページインは何回行われるか。ここで、初期状態では、主記憶には何も読み込まれていないものとする。",
         "2", "3", "5", "6", "ウ"),
        ("FIFO", "ソフトウェア",
         "スタック操作の特徴を表す用語はどれか。",
         "FIFO", "LIFO", "LILO", "LRU", "イ"),
        ("GPL", "ソフトウェア",
         "GPLの下で公開されたOSSを使い、ソースコードを公開しなかった場合にライセンス違反となるものはどれか。",
         "OSSとアプリケーションソフトウェアとのインタフェースを開発し、販売している。",
         "OSSの改変を他社に委託し、自社内で使用している。",
         "OSSの入手、改変、販売をすべて自社で行っている。",
         "OSSを利用して性能テストを行った自社開発ソフトウェアを販売している。", "ウ"),
        ("IDE", "ソフトウェア",
         "EUCの説明として、適切なものはどれか。",
         "エディタ、コンパイラ、デバッガなどプログラミングに必要なツールが一つに統合され、一つのインタフェースで扱えるようになっている開発環境である。",
         "簡易なGUI構築、ウィザードによるプログラムスケルトンの作成、ASP(ActiveServerPages)の利用などによって、Web環境で稼働するシステムを開発することができる。",
         "簡易なGUI構築ツールを使って、システム開発の初期の段階で画面を作成し、機能や操作性などを確認しながら、開発を行う手法である。",
         "利用者自身が、表計算ソフトや簡易データベースなどを活用し、業務を遂行することである。", "エ"),
        ("LAN", "ソフトウェア",
         "OSI基本参照モデルの各層で中継する装置を、物理層で中継する装置、データリンク層で中継する装置、ネットワーク層で中継する装置の順に並べたものはどれか。",
         "ブリッジ、リピータ、ルータ", "ブリッジ、ルータ、リピータ", "リピータ、ブリッジ、ルータ", "リピータ、ルータ、ブリッジ", "ウ"),
        ("OSI基本参照モデル", "ソフトウェア",
         "OSI基本参照モデルの第3層に位置し、通信の経路選択機能や中継機能を果たす層はどれか。",
         "セション層", "データリンク層", "トランスポート層", "ネットワーク層", "エ"),

        # =================================================
        # 3. データベース（8問）
        # =================================================
        ("ACID特性", "データベース",
         "トランザクションが、データベースに対する更新処理を完全に行うか、全く処理しなかったかのように取り消すか、のどちらかの結果になることを保証する特性はどれか。",
         "一貫性(consistency)", "原子性(atomicity)", "耐久性(durability)", "独立性(isolation)", "イ"),
        ("ACID特性", "データベース",
         "トランザクションのACID特性に関する記述のうち、適切なものはどれか。",
         "コミット後にシステム障害が発生した場合、その内容は変更前の状態に戻される。",
         "トランザクションが同時に実行されても、互いに干渉しない。",
         "トランザクションの実行の結果、データベースの整合性が崩れることも許容する。",
         "トランザクションの途中でシステム障害が発生しても、障害発生時までの変更内容は保存される。", "イ"),
        ("B-treeインデックス", "データベース",
         "“売上”表への次の検索処理のうち、B-treeインデックスよりもハッシュインデックスを設定した方が適切なものはどれか。ここで、インデックスを設定する列を＜＞内に示す。\n\n売上（伝票番号、売上年月日、商品名、利用者ID、店舗番号、売上金額）",
         "売上金額が1万円以上の売上を検索する。＜売上金額＞",
         "売上年月日が今月の売上を検索する。＜売上年月日＞",
         "商品名が’DB’で始まる売上を検索する。＜商品名＞",
         "利用者IDが’1001’の売上を検索する。＜利用者ID＞", "エ"),
        ("DDL", "データベース",
         "DBMSにおいて、スキーマを決める機能はどれか。",
         "機密保護機能", "障害回復機能", "定義機能", "保全機能", "ウ"),
        ("DML", "データベース",
         "タグを使って文書の論理構造や属性を記述する方法を定めた国際規格で、電子的な文書の管理や交換を容易に行うための標準文書記述はどれか。",
         "DML", "HTML", "SGML", "STEP", "ウ"),
        ("GRANT文", "データベース",
         "表に対するSQLのGRANT文の説明として、適切なものはどれか。",
         "パスワードを設定してデータベースへの接続を制限する。",
         "ビューを作成して、ビューの基となる表のアクセスできる行や列を制限する。",
         "表のデータを暗号化して、第三者がアクセスしてもデータの内容が分からないようにする。",
         "表の利用者に対し、表への問合せ、更新、追加、削除などの操作権限を付与する。", "エ"),
        ("INSERT文", "データベース",
         "カーソル操作に関する記述のうち、適切なものはどれか。",
         "INSERT文を実行する前に、OPEN文を実行してカーソルを開いておかなければならない。",
         "PREPARE文は、与えられたSQL文を実行し、その結果を自分のプログラム中に記憶する。",
         "カーソル操作によって複数行を一括更新することが可能となる。",
         "プログラム言語は通常レコード単位の処理を行うのに対し、SQLでは集合単位の処理を行うので、その間をカーソルによって橋渡しする。", "エ"),
        ("OLTP", "データベース",
         "システムの性能評価に関する記述として、適切なものはどれか。",
         "OLTP(Online Transaction Processing)では、システムの性能評価にMIPS値が用いられている。",
         "応答時間やターンアラウンドタイムは、システム運用管理者の視点に立った性能評価指標である。",
         "システム資源の使用率が高くなれば、それに伴って応答時間も改善されるのが一般的である。",
         "単位時間内に処理できるトランザクションやジョブの件数は、システムの性能を評価する際に重要である。", "エ"),

        # =================================================
        # 4. ネットワーク（8問）
        # =================================================
        ("ARP", "ネットワーク",
         "TCP/IPネットワークにおけるARPの説明として、適切なものはどれか。",
         "IPアドレスからMACアドレスを得るプロトコルである。",
         "ネットワークにおける誤り制御のためのプロトコルである。",
         "ゲートウェイ間のホップ数によって経路を制御するプロトコルである。",
         "端末に対して動的にIPアドレスを割り当てるためのプロトコルである。", "ア"),
        ("CGI", "ネットワーク",
         "Webサーバにおいて、クライアントからの要求に応じてアプリケーションプログラムを実行して、その結果をブラウザに返すなどのインタラクティブなページを実現するために、Webサーバと外部プログラムを連携させる仕組みはどれか。",
         "CGI", "HTML", "MIME", "URL", "ア"),
        ("DHCP", "ネットワーク",
         "DHCPの説明として、適切なものはどれか。",
         "IPアドレスの設定を自動化するためのプロトコルである。",
         "ディレクトリサービスにアクセスするためのプロトコルである。",
         "電子メールを転送するためのプロトコルである。",
         "プライベートIPアドレスをグローバルIPアドレスに変換するためのプロトコルである。", "ア"),
        ("DNS", "ネットワーク",
         "TCP/IPネットワークでDNSが果たす役割はどれか。",
         "PCやプリンターなどからのIPアドレス付与の要求に対し、サーバに登録してあるIPアドレスの中から使用されていないIPアドレスを割り当てる。",
         "サーバにあるプログラムを、サーバのIPアドレスを意識することなく、プログラム名の指定だけで呼び出すようにする。",
         "社内のプライベートIPアドレスをグローバルIPアドレスに変換し、インターネットへのアクセスを可能にする。",
         "ドメイン名やホスト名などとIPアドレスとを対応付ける。", "エ"),
        ("NAT", "ネットワーク",
         "IPv4において、インターネット接続用ルータのNAT機能の説明として、適切なものはどれか。",
         "インターネットへのアクセスをキャッシュしておくことによって、その後に同じIPアドレスのWebサイトへアクセスする場合、表示を高速化できる機能である。",
         "通信中のIPパケットを検査して、インターネットからの攻撃や侵入を検知する機能。",
         "特定の端末宛てのIPパケットだけを通過させる機能である。",
         "プライベートIPアドレスとグローバルIPアドレスを相互に変換する機能である。", "エ"),
        ("RADIUS", "ネットワーク",
         "無線LANやVPN接続などで利用され、利用者を認証するためのシステムはどれか。",
         "DES", "DNS", "IDS", "RADIUS", "エ"),
        ("SSID", "ネットワーク",
         "無線LANで用いられるSSIDの説明として、適切なものはどれか。",
         "48ビットのネットワーク識別子であり、アクセスポイントのMACアドレスと一致する。",
         "48ビットのホスト識別子であり、有線LANのMACアドレスと同様の働きをする。",
         "最長32オクテットのネットワーク識別子であり、接続するアクセスポイントの選択に用いられる。",
         "最長32オクテットのホスト識別子であり、ネットワーク上で一意である。", "ウ"),
        ("ネットワーク層", "ネットワーク",
         "OSI基本参照モデルにおいて、エンドシステム間のデータ伝送の中継と経路制御の機能をもつ層はどれか。",
         "セッション層", "トランスポート層", "データリンク層", "ネットワーク層", "エ"),

        # =================================================
        # 5. セキュリティ（8問）
        # =================================================
        ("AES", "セキュリティ",
         "公開鍵暗号方式の暗号アルゴリズムはどれか。",
         "AES", "KCipher-2", "RSA", "SHA-256", "ウ"),
        ("CA", "セキュリティ",
         "公開鍵暗号方式を採用した電子商取引において、認証局(CA)の役割はどれか。",
         "取引当事者間で共有する秘密鍵を管理する。",
         "取引当事者の公開鍵に対するデジタル証明書を発行する。",
         "取引当事者のデジタル証明書を管理する。",
         "取引当事者のパスワードを管理する。", "イ"),
        ("CAPTCHA", "セキュリティ",
         "CAPTCHAの目的はどれか。",
         "Webサイトなどにおいて、コンピュータではなく、人間がアクセスしていることを確認する。",
         "公開鍵暗号と共通鍵暗号を組み合わせて、メッセージを効率よく暗号化する。",
         "通信回線を流れるパケットをキャプチャして、パケットの内容の表示や解析、集計を行う。",
         "電子政府推奨暗号の安全性を評価し、暗号技術の適切な実装法、運用法を調査、検討する。", "ア"),
        ("DMZ", "セキュリティ",
         "1台のファイアウォールによって、外部セグメント、DMZ、内部セグメントの三つのセグメントに分割されたネットワークがある。このネットワークにおいて、Webサーバと、重要なデータをもつデータベースサーバから成るシステムを使って、利用者向けのサービスをインターネットに公開する場合、インターネットからの不正アクセスから重要なデータを保護するためのサーバの設置方法のうち、最も適切なものはどれか。ここで、ファイアウォールでは、外部セグメントとDMZとの間及びDMZと内部セグメントとの間の通信は特定のプロトコルだけを許可し、外部セグメントと内部セグメントとの間の直接の通信は許可しないものとする。",
         "WebサーバとデータベースサーバをDMZに設置する。",
         "Webサーバとデータベースサーバを内部セグメントに設置する。",
         "WebサーバをDMZに、データベースサーバを内部セグメントに設置する。",
         "Webサーバを外部セグメントに、データベースサーバをDMZに設置する。", "ウ"),
        ("IDS", "セキュリティ",
         "IDSの機能はどれか。",
         "PCにインストールされているソフトウェア製品が最新のバージョンであるかどうかを確認する。",
         "検査対象の製品にテストデータを送り、製品の応答や挙動から脆弱性を検出する。",
         "サーバやネットワークを監視し、侵入や侵害を検知した場合に管理者へ通知する。",
         "情報システムの運用管理状況などの情報セキュリティ対策状況と企業情報を入力し、組織の情報セキュリティへの取組み状況を自己診断する。", "ウ"),
        ("IPS", "セキュリティ",
         "IPSの説明はどれか。",
         "Webサーバなどの負荷を軽減するために、暗号化や復号の処理を高速に行う専用ハードウェア",
         "サーバやネットワークへの侵入を防ぐために、不正な通信を検知して遮断する装置",
         "システムの脆弱性を見つけるために、疑似的に攻撃を行い侵入を試みるツール",
         "認可されていない者による入室を防ぐために、指紋、虹彩などの生体情報を用いて本人認証を行うシステム", "イ"),
        ("IPsec", "セキュリティ",
         "OSI基本参照モデルのネットワーク層で動作し、\"認証ヘッダー（AH）\"と\"暗号ペイロード（ESP）\"の二つのプロトコルを含むものはどれか。",
         "IPsec", "S/MIME", "SSH", "XML暗号", "ア"),
        ("PKI", "セキュリティ",
         "PKIにおける認証局が、信頼できる第三者機関として果たす役割はどれか。",
         "利用者からの要求に対して正確な時刻を返答し、時刻合わせを可能にする。",
         "利用者から要求された電子メールの本文に対して、デジタル署名を付与する。",
         "利用者やサーバの公開鍵を証明するデジタル証明書を発行する。",
         "利用者やサーバの秘密鍵を証明するデジタル証明書を発行する。", "ウ"),

        # =================================================
        # 6. システム開発技術（14問）
        # =================================================
        ("DFD", "システム開発技術",
         "構造化分析におけるDFDに関する記述として、適切なものはどれか。",
         "システムの取り得る状態を円で表し、ある状態から次の状態への遷移を矢印で表す図である。",
         "処理の流れ、処理対象のデータ、使用する装置などを表す図である。",
         "要求された機能を幾つかの単位に分割して、その単位間のデータの流れを表す図である。",
         "レコードを長方形の箱で表し、各レコードの関係を矢印で表す図である。", "ウ"),
        ("DFD", "システム開発技術",
         "DFDの説明はどれか。",
         "業務などの処理手順を流れ図記号を用いて視覚的に表現したもの",
         "システムの状態がどのように推移していくかを視覚的に表現したもの",
         "実体及び実体間の関連という概念を用いてデータの構造を視覚的に表現したもの",
         "適用業務をデータの流れに注目して視覚的に表現したもの", "エ"),
        ("E-R図", "システム開発技術",
         "E-R図の説明はどれか。",
         "オブジェクト指向モデルを表現する図である。",
         "時間や行動などに応じて、状態が変化する状況を表現する図である。",
         "対象とする世界を実体と関連の二つの概念で表現する図である。",
         "データの流れを視覚的に分かりやすく表現する図である。", "ウ"),
        ("E-R図", "システム開発技術",
         "E-R図の説明のうち、適切なものはどれか。",
         "エンティティタイプ間には、1対多、多対多などのリレーションシップがある。",
         "エンティティタイプ間の関連は、参照側から被参照側への方向の矢印線で表現する。",
         "エンティティタイプには属性をもたせないで、リレーションシップタイプに属性をもたせる。",
         "エンティティタイプの中に関連先のエンティティ名を記述することによって、リレーションシップを表す。", "ア"),
        ("E-R図", "システム開発技術",
         "E-R図で表せるものはどれか。",
         "エンティティ間の関連", "エンティティの型とインスタンスの関連", "データとプロセスの関連", "プロセス間の関連", "ア"),
        ("GUI", "システム開発技術",
         "GUIの部品の一つであるラジオボタンの用途として、適切なものはどれか。",
         "幾つかの項目について、それぞれの項目を選択するかどうかを指定する。",
         "幾つかの選択項目から一つを選ぶときに、選択項目にないものはテキストボックスに入力する。",
         "互いに排他的な幾つかの選択項目から一つを選ぶ。",
         "特定の項目を選択することによって表示される一覧形式の項目の中から一つを選ぶ。", "ウ"),
        ("GUI", "システム開発技術",
         "GUI画面の設計において、キーボードの操作に慣れている利用者と、慣れていない利用者のどちらにも、操作性の良いユーザーインタフェースを実現するための留意点のうち、適切なものはどれか。",
         "キーボードから入力させる項目数を最少にして、できる限り項目の一覧からマウスで選択させるようにする。",
         "使用頻度の高い操作は、マウスをダブルクリックして実行できるようにする。",
         "できる限り多くの操作に対して、マウスとキーボードの両方のインタフェースを用意する。",
         "入力原票の形式にとらわれずに、必須項目など重要なものは1か所に集めて配置し、入力漏れがないようにする。", "ウ"),
        ("HIPO", "システム開発技術",
         "ソフトウェアの設計図法の一つであるHIPOを構成するものの組合せはどれか。",
         "外部、データフロー、詳細ダイアグラム",
         "処理、コンテキストダイアグラム、図式目次",
         "図式目次、総括ダイアグラム、詳細ダイアグラム",
         "データストア、データフロー、処理", "ウ"),
        ("IoT", "システム開発技術",
         "IoT(Internet of Things)を説明したものはどれか。",
         "インターネットとの接続を前提として設計されているデータセンターのことであり、サーバ運用に支障を来さないように、通信回線の品質管理、サーバのメンテナンス、空調設備、瞬断や停電に対応した電源対策などが施されている。",
         "インターネットを通じて行う電子商取引の一つの形態であり、出品者がWebサイト上に、商品の名称、写真、最低価格などの情報を掲載し、期限内に最高額を提示した入札者が商品を落札する、代表的なCtoC取引である。",
         "広告主のWebサイトへのリンクを設定した画像を広告媒体となるWebサイトに掲載するバナー広告や、広告主のWebサイトの宣伝をメールマガジンに掲載するメール広告など、インターネットを使った広告のことである。",
         "コンピュータなどの情報通信機器だけでなく様々なものに通信機能をもたせ、インターネットに接続することによって自動認識や遠隔計測を可能にし、大量のデータを収集・分析して高度な判断サービスや自動制御を実現することである。", "エ"),
        ("IoT", "システム開発技術",
         "IoTの構成要素に関する記述として、適切なものはどれか。",
         "アナログ式の機器を除く、デジタル式の機器が対象となる。",
         "インターネット又は閉域網に接続できる全てのものが対象となる。",
         "自律的にデータを収集してデータ分析を行う機器だけが対象となる。",
         "人や生物を除く、形のある全てのものが対象となる。", "イ"),
        ("IoT", "システム開発技術",
         "IoT(Internet of Things)の実用例として、適切でないものはどれか。",
         "インターネットにおけるセキュリティの問題を回避する目的で、サーバに接続せず、単独でファイルの管理、演算処理、印刷処理などの作業を行うコンピュータ",
         "大型の機械などにセンサーと通信機能を内蔵して、稼働状況、故障箇所、交換が必要な部品などを、製造元がインターネットを介してリアルタイムに把握できるシステム",
         "検針員に代わって、電力会社と通信して電力使用量を送信する電力メーター",
         "自動車同士及び自動車と路側機が通信することによって、自動車の位置情報をリアルタイムに収集して、渋滞情報を配信するシステム", "ア"),
        ("UML", "システム開発技術",
         "システム開発において、UMLで用いられる図式はどれか。",
         "DFD", "E-R図", "クラス図", "流れ図", "ウ"),
        ("UML", "システム開発技術",
         "UML2.0において、オブジェクト間の相互作用を時系列に表す図はどれか。",
         "アクティビティ図", "コンポーネント図", "シーケンス図", "状態遷移図", "ウ"),
        ("UML", "システム開発技術",
         "業務プロセスのモデリング表記法として用いられ、複数のモデル図法を体系化したものはどれか。",
         "DFD", "E-R図", "UML", "状態遷移図", "ウ"),

        # =================================================
        # 7. 企業活動（9問）
        # =================================================
        ("BCM", "企業活動",
         "システム障害を想定した事業継続計画(BCP)を策定する場合、ビジネスインパクト分析での実施事項はどれか。",
         "BCPの有効性を検証するためのテストを実施する。",
         "情報システム障害時の代替手順と復旧手順について関係者を集めて教育する。",
         "情報システムに関する内外の環境の変化を踏まえてBCPの内容を見直す。",
         "情報システムに許容される最大停止時間を決定する。", "エ"),
        ("BCM / BCP", "企業活動",
         "BCP(事業継続計画)の策定、運用に関する記述として、適切なものはどれか。",
         "ITに依存する業務の復旧は、技術的に容易であることを基準に優先付けする。",
         "計画の内容は、経営戦略上の重要事項となるので、上級管理者だけに周知する。",
         "計画の内容は、自社組織が行う範囲に限定する。",
         "自然災害に加え、情報システムの機器故障やマルウェア感染も検討範囲に含める。", "エ"),
        ("BCP", "企業活動",
         "BCPの説明はどれか。",
         "企業の戦略を実現するために、財務、顧客、内部ビジネスプロセス、学習と成長の視点から戦略を検討したもの",
         "企業の目標を達成するために業務内容や業務の流れを可視化し、一定のサイクルをもって継続的に業務プロセスを改善するもの",
         "業務効率の向上、業務コストの削減を目的に、業務プロセスを対象としてアウトソースを実施するもの",
         "事業中断の原因とリスクを想定し、未然に回避又は被害を受けても速やかに回復できるように方針や行動手順を規定したもの", "エ"),
        ("BI", "企業活動",
         "BI(Business Intelligence)を説明したものはどれか。",
         "企業内外のデータを蓄積し、分類・加工・分析して活用することによって、企業の意思決定の迅速化を支援する手法",
         "企業内の慣行などにとらわれず、業務プロセスを抜本的に再構築することによって、コスト・品質・サービスなどを改善する手法",
         "企業内の業務の流れを可視化し、業務改善サイクルを適用することによって、継続的な業務改善を図る手法",
         "企業内の異なるシステムを互いに連結し、データやプロセスの統合を図ることによって、システムを全体として効率よく活用する手法", "ア"),
        ("BI", "企業活動",
         "BI(Business Intelligence)の活用事例として、適切なものはどれか。",
         "競合する他社が発行するアニュアルレポートなどの刊行物を入手し、経営戦略や財務状況を把握する。",
         "業績の評価や経営戦略の策定を行うために、業務システムなどに蓄積された膨大なデータを分析する。",
         "電子化された学習教材を社員がネットワーク経由で利用することを可能にし、学習・成績管理を行う。",
         "りん議や決裁など、日常の定型的業務を電子化することによって、手続きを確実に行い、処理を迅速にする。", "イ"),
        ("BPM", "企業活動",
         "企業活動におけるBPM(Business Process Management)の目的はどれか。",
         "業務プロセスの継続的な改善", "経営資源の有効活用", "顧客情報の管理、分析", "情報資源の分析、有効活用", "ア"),
        ("OC曲線", "企業活動",
         "抜取り検査において、ある不良率のロットがどれだけの確率で合格するかを知ることができるものはどれか。",
         "OC曲線", "ゴンペルツ曲線", "バスタブ曲線", "ロジスティック曲線", "ア"),
        ("PDPC", "企業活動",
         "PDPCを説明したものはどれか。",
         "アンケートなどで得られる言語データを、それが語っている意味の近さに注目し、意味の近いもの同士を統合することで、言語データを要約する手法であり、断片的で漠然としたイメージを具体化するときに役立つ。",
         "工程の開始から完了までの各作業を、それぞれの関係を保ちながら時系列に並べて矢印で結んだ図であり、ある作業に遅れが生じたときの全体日程への影響を把握したり、最短日程を算出したりするのに役立つ。",
         "実施過程で起こりうる不測の事態を事前に予測しながら、計画の開始から最終結果に至る過程や手順を時間の推移に従って矢印で結合した図であり、試行錯誤を避けられない状況における最適策の立案に役立つ。",
         "左端に最も大きな目的を書き、その右側に目的を達成するための手段を書き、さらに目的と手段の連鎖を展開して右端を最終手段である実施項目とする図であり、その実現可能性や経済性などを検討して、採用すべき実施項目の決定に役立つ。", "ウ"),
        ("PDPC", "企業活動",
         "システムの運用設計においては、運用操作ミスを防止するために、あらゆる場合を想定した設計を行うことが大切である。これまでの経験を生かしながら、未知の状況を先読みして対処手順の検討、問題点の所在の確認を行う必要がある。これをまとめるときに活用できる手法はどれか。",
         "PDPC法", "アローダイアグラム法", "系統図法", "連関図法", "ア"),
    ]

    cur.executemany("""
    INSERT INTO questions (term_name, sub_category, question_text, choice_a, choice_b, choice_c, choice_d, correct_ans)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, all_questions_data)

    conn.commit()
    conn.close()

init_and_setup_db()

# ---------------------------------------------------------
# 3. セッション状態の初期化
# ---------------------------------------------------------
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.user_id = ""
    st.session_state.user_name = ""
    st.session_state.major_type = "文系・初学者"

if "test_mode" not in st.session_state:
    st.session_state.test_mode = "HOME"

if "test_questions" not in st.session_state:
    st.session_state.test_questions = []
if "test_index" not in st.session_state:
    st.session_state.test_index = 0
if "test_user_answers" not in st.session_state:
    st.session_state.test_user_answers = {}
if "current_test_type" not in st.session_state:
    st.session_state.current_test_type = ""
if "start_time" not in st.session_state:
    st.session_state.start_time = None

# ---------------------------------------------------------
# 4. ログイン画面
# ---------------------------------------------------------
if not st.session_state.logged_in:
    st.markdown('<h1 translate="no">📝 基本情報技術者試験 効果検証システム</h1>', unsafe_allow_html=True)
    st.subheader("被験者ログイン")
    
    col1, _ = st.columns([1.2, 1])
    with col1:
        input_uid = st.text_input("学籍番号 または 被験者ID：", placeholder="例: G23937")
        input_name = st.text_input("お名前：", placeholder="例: 奥田 さえ")
        input_major = st.radio("専攻・バックグラウンドを選択：", ["文系・初学者", "情報科学科・理系"], horizontal=True)
        
        if st.button("ログインして評価テストに進む", type="primary"):
            if input_uid.strip() and input_name.strip():
                conn = get_db()
                cur = conn.cursor()
                cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    user_name TEXT,
                    last_login DATETIME
                )
                """)
                cur.execute("""
                INSERT INTO users (user_id, user_name, last_login) VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET last_login=CURRENT_TIMESTAMP, user_name=?
                """, (input_uid.strip(), input_name.strip(), input_name.strip()))
                conn.commit()
                conn.close()
                
                st.session_state.logged_in = True
                st.session_state.user_id = input_uid.strip()
                st.session_state.user_name = input_name.strip()
                st.session_state.major_type = input_major
                
                logger.info(f"TEST_USER_LOGIN: user_id={input_uid.strip()}, name={input_name.strip()}, major={input_major}")
                st.rerun()
            else:
                st.error("学籍番号とお名前を入力してください。")
    st.stop()

# ---------------------------------------------------------
# 5. サイドバー（常時表示）
# ---------------------------------------------------------
with st.sidebar:
    st.markdown(f'<div translate="no">👤 被験者: <b>{st.session_state.user_name}</b> さん<br><small>ID: {st.session_state.user_id} ｜ {st.session_state.major_type}</small></div>', unsafe_allow_html=True)
    st.markdown("---")
    
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT test_type, score, total_questions FROM test_results WHERE user_id = ?", (st.session_state.user_id,))
    completed_tests = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
    conn.close()

    st.subheader("📊 受験ステータス")
    pre_status = f"✅ 完了 ({completed_tests['事前テスト'][0]}/{completed_tests['事前テスト'][1]})" if "事前テスト" in completed_tests else "❌ 未受験"
    post_status = f"✅ 完了 ({completed_tests['事後テスト'][0]}/{completed_tests['事後テスト'][1]})" if "事後テスト" in completed_tests else "❌ 未受験"
    
    st.write(f"・事前テスト: {pre_status}")
    st.write(f"・事後テスト: {post_status}")

    st.markdown("---")
    if st.button("ログアウト", use_container_width=True):
        st.session_state.logged_in = False
        st.session_state.test_mode = "HOME"
        st.rerun()

# ---------------------------------------------------------
# 6. 出題ロジック・共通提出関数
# ---------------------------------------------------------
def generate_test_questions(test_type, user_id):
    """
    分野ごとの問題数を固定し、被験者ごとにランダムに10問を抽出する。
    事後テストの場合は、事前テストで出題された問題を完全に除外する。
    """
    conn = get_db()
    cur = conn.cursor()

    used_q_ids = set()
    used_terms = set()

    # 事後テストの場合、事前テストで出題済みの問題ID・用語を取得
    if test_type == "事後テスト":
        cur.execute("""
        SELECT DISTINCT question_id, term_name FROM test_logs
        WHERE user_id = ? AND test_type = '事前テスト'
        """, (user_id,))
        for row in cur.fetchall():
            if row[0] is not None:
                used_q_ids.add(row[0])
            if row[1] is not None:
                used_terms.add(row[1])

    selected_questions = []

    for sub_cat, quota in CATEGORY_QUOTAS:
        cur.execute("""
        SELECT id, term_name, sub_category, question_text,
               choice_a, choice_b, choice_c, choice_d, correct_ans
        FROM questions
        WHERE sub_category = ?
        """, (sub_cat,))
        candidates = cur.fetchall()

        # 事前テストで出題済みの問題IDを完全に除外
        valid_candidates = [q for q in candidates if q[0] not in used_q_ids]

        # 念のため候補が不足した場合のフォールバック
        if len(valid_candidates) < quota:
            valid_candidates = candidates

        # 可能な限り同じキーワード（用語）の重複も避けてランダム選出
        picked = []
        used_in_this_cat = set(used_terms)
        shuffled = valid_candidates.copy()
        random.shuffle(shuffled)

        for q in shuffled:
            if len(picked) < quota and q[1] not in used_in_this_cat:
                picked.append(q)
                used_in_this_cat.add(q[1])

        # 同一キーワード問題しか残っていない場合は、問題IDが重複しない残りから補充
        if len(picked) < quota:
            picked_ids = {p[0] for p in picked}
            for q in shuffled:
                if len(picked) < quota and q[0] not in picked_ids:
                    picked.append(q)
                    picked_ids.add(q[0])

        selected_questions.extend(picked)

    conn.close()

    # 出題順を被験者ごとにランダムにシャッフル
    random.shuffle(selected_questions)
    return selected_questions

def save_and_submit_test(test_type, total):
    """解答結果をローカルDBとGitHub CSVの両方に保存する共通関数"""
    conn = get_db()
    cur = conn.cursor()
    correct_count = 0
    jst = timezone(timedelta(hours=9))
    now_str = datetime.now(jst).strftime('%Y-%m-%d %H:%M:%S')
    
    q_list = st.session_state.test_questions
    detail_csv_rows = []

    for i, q in enumerate(q_list):
        q_id, q_term, q_sub_cat, q_text, c_a, c_b, c_c, c_d, c_ans = q
        a_data = st.session_state.test_user_answers.get(i, {})
        selected_choice = a_data.get("selected_choice", "未解答")
        
        is_corr = 1 if selected_choice == c_ans.strip() else 0
        if is_corr:
            correct_count += 1
            
        cur.execute("""
        INSERT INTO test_logs (user_id, test_type, question_id, term_name, sub_category, selected_choice, correct_ans, is_correct)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (st.session_state.user_id, test_type, q_id, q_term, q_sub_cat, selected_choice, c_ans, is_corr))

        detail_csv_rows.append([
            now_str,
            st.session_state.user_id,
            st.session_state.user_name,
            test_type,
            q_sub_cat,
            q_term,
            selected_choice,
            c_ans.strip(),
            "○" if is_corr else "×"
        ])
    
    acc_rate = (correct_count / total) * 100
    cur.execute("""
    INSERT INTO test_results (user_id, test_type, score, total_questions, accuracy_rate)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT(user_id, test_type) DO UPDATE SET score=?, accuracy_rate=?, completed_at=CURRENT_TIMESTAMP
    """, (st.session_state.user_id, test_type, correct_count, total, acc_rate, correct_count, acc_rate))
    
    conn.commit()
    conn.close()

    # GitHubへ詳細解答履歴とテスト結果をCSV保存
    append_csv_to_github(
        "test_logs.csv",
        detail_csv_rows,
        ["解答日時", "学籍番号_ID", "アカウント名", "テスト種別", "分野", "対象用語", "選択解答", "正解", "正誤"]
    )
    append_csv_to_github(
        "test_results.csv",
        [[now_str, st.session_state.user_id, st.session_state.user_name, st.session_state.major_type, test_type, correct_count, total, round(acc_rate, 1)]],
        ["完了日時", "学籍番号_ID", "アカウント名", "専攻", "テスト種別", "点数", "満点", "正答率"]
    )
    
    logger.info(f"TEST_COMPLETED: user={st.session_state.user_id}, type={test_type}, score={correct_count}/{total}")
    st.session_state.test_mode = "RESULT_VIEW"

def render_javascript_timer(start_timestamp, limit_seconds):
    timer_html = f"""
    <div id="timer-box" style="text-align: right; font-size: 22px; font-weight: bold; color: darkorange; font-family: sans-serif;">
        ⏳ 残り時間: <span id="timer-text">--:--</span>
    </div>
    <script>
        const startTime = {start_timestamp};
        const limitSeconds = {limit_seconds};
        
        function updateTimer() {{
            const now = Math.floor(Date.now() / 1000);
            const elapsed = now - startTime;
            const remaining = Math.max(0, limitSeconds - elapsed);
            
            const mins = String(Math.floor(remaining / 60)).padStart(2, '0');
            const secs = String(remaining % 60).padStart(2, '0');
            
            const timerElem = document.getElementById("timer-text");
            const boxElem = document.getElementById("timer-box");
            if (timerElem) {{
                timerElem.innerText = mins + ":" + secs;
                if (remaining < 60) {{
                    boxElem.style.color = "red";
                }}
            }}
        }}
        updateTimer();
        setInterval(updateTimer, 1000);
    </script>
    """
    components.html(timer_html, height=45)

# ---------------------------------------------------------
# 7. メイン画面の挙動制御
# ---------------------------------------------------------
if st.session_state.test_mode == "HOME":
    st.title("📝 効果測定システム（事前・事後テスト）")
    st.write("学習システムの利用効果を検証するため、学習前と学習後にそれぞれ10問のテストを行います。")
    st.warning("⏱️ **制限時間: 各テスト 7分（420秒）**")
    st.info("※ 事前テストと事後テストは、出題される分野構成（全7分野・計10問）が同一となるよう設計されています。")

    col1, col2 = st.columns(2)
    
    with col1:
        st.subheader("1. 事前テスト")
        st.write("学習システムを利用する前に受験してください。")
        if "事前テスト" in completed_tests:
            st.success(f"受講済み（スコア: {completed_tests['事前テスト'][0]} / {completed_tests['事前テスト'][1]}）")
            if st.button("事前テスト結果を再確認する"):
                st.session_state.current_test_type = "事前テスト"
                st.session_state.test_mode = "RESULT_VIEW"
                st.rerun()
        else:
            if st.button("🚀 事前テストを開始する", type="primary", use_container_width=True):
                st.session_state.test_questions = generate_test_questions("事前テスト", st.session_state.user_id)
                st.session_state.test_index = 0
                st.session_state.test_user_answers = {}
                st.session_state.current_test_type = "事前テスト"
                st.session_state.start_time = time.time()
                st.session_state.test_mode = "TEST_RUN"
                logger.info(f"PRE_TEST_START: user_id={st.session_state.user_id}")
                st.rerun()

    with col2:
        st.subheader("2. 事後テスト")
        st.write("学習システムでの学習を終えた後に受験してください。")
        if "事後テスト" in completed_tests:
            st.success(f"受講済み（スコア: {completed_tests['事後テスト'][0]} / {completed_tests['事後テスト'][1]}）")
            if st.button("事後テスト結果を再確認する"):
                st.session_state.current_test_type = "事後テスト"
                st.session_state.test_mode = "RESULT_VIEW"
                st.rerun()
        else:
            can_start = "事前テスト" in completed_tests
            if st.button("🚀 事後テストを開始する", type="primary", use_container_width=True, disabled=not can_start):
                st.session_state.test_questions = generate_test_questions("事後テスト", st.session_state.user_id)
                st.session_state.test_index = 0
                st.session_state.test_user_answers = {}
                st.session_state.current_test_type = "事後テスト"
                st.session_state.start_time = time.time()
                st.session_state.test_mode = "TEST_RUN"
                logger.info(f"POST_TEST_START: user_id={st.session_state.user_id}")
                st.rerun()
            if not can_start:
                st.caption("⚠️ 事前テスト完了後に開放されます。")

elif st.session_state.test_mode == "TEST_RUN":
    q_list = st.session_state.test_questions
    idx = st.session_state.test_index
    total = len(q_list)
    test_type = st.session_state.current_test_type

    col_title, col_timer = st.columns([2, 1])
    with col_title:
        st.markdown(f"## 📝 {test_type} （{idx + 1} / {total} 問）")
    with col_timer:
        render_javascript_timer(int(st.session_state.start_time), TEST_LIMIT_SECONDS)

    elapsed_time = time.time() - st.session_state.start_time
    if elapsed_time >= TEST_LIMIT_SECONDS:
        st.error("⏰ 制限時間の7分が経過しました。自動的に解答を提出します。")
        save_and_submit_test(test_type, total)
        st.rerun()
    
    if idx < total:
        q = q_list[idx]
        q_id, q_term, q_sub_cat, q_text, c_a, c_b, c_c, c_d, c_ans = q

        st.progress((idx + 1) / total)
        st.markdown(f"### Q{idx + 1}. {q_text}")

        choices = [f"ア: {c_a}", f"イ: {c_b}", f"ウ: {c_c}", f"エ: {c_d}"]
        already_selected = st.session_state.test_user_answers.get(idx, {}).get("selected_choice", None)
        default_index = [c[0] for c in choices].index(already_selected) if already_selected else 0

        user_choice = st.radio("選択肢：", choices, index=default_index, key=f"test_radio_{idx}")
        selected_char = user_choice[0]

        col_prev, col_next = st.columns([1, 1])
        
        with col_prev:
            if idx > 0:
                if st.button("⬅️ 前の問題へ"):
                    st.session_state.test_user_answers[idx] = {
                        "q_id": q_id, "term": q_term, "sub_cat": q_sub_cat,
                        "selected_choice": selected_char, "correct_ans": c_ans
                    }
                    st.session_state.test_index -= 1
                    st.rerun()

        with col_next:
            btn_label = "次の問題へ ➔" if (idx + 1) < total else "テストを提出する 🏁"
            if st.button(btn_label, type="primary"):
                st.session_state.test_user_answers[idx] = {
                    "q_id": q_id, "term": q_term, "sub_cat": q_sub_cat,
                    "selected_choice": selected_char, "correct_ans": c_ans
                }
                
                if (idx + 1) < total:
                    st.session_state.test_index += 1
                    st.rerun()
                else:
                    save_and_submit_test(test_type, total)
                    st.rerun()

elif st.session_state.test_mode == "RESULT_VIEW":
    test_type = st.session_state.current_test_type
    st.title(f"🏆 {test_type} 結果")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT score, total_questions, accuracy_rate FROM test_results WHERE user_id = ? AND test_type = ?", (st.session_state.user_id, test_type))
    res = cur.fetchone()
    
    if res:
        score, total, rate = res
        st.metric("正解数 / 出題数", f"{score} / {total} 問", f"正答率 {rate:.1f}%")
        
        st.markdown("---")
        st.subheader("📋 出題分野別の正誤分析")
        
        df_logs = pd.read_sql("""
        SELECT sub_category AS 分野, term_name AS 対象用語, selected_choice AS あなたの回答, correct_ans AS 正解,
               CASE WHEN is_correct = 1 THEN '✅ 正解' ELSE '❌ 不正解' END AS 判定
        FROM test_logs
        WHERE user_id = ? AND test_type = ?
        """, conn, params=(st.session_state.user_id, test_type))
        
        st.dataframe(df_logs, use_container_width=True)

    conn.close()

    if st.button("🏠 ホームへ戻る", type="primary"):
        st.session_state.test_mode = "HOME"
        st.rerun()
