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
# 2. テスト用テーブルの初期化＆全7分野・各3単語（計42問）の問題データ登録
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
        extra_flag TEXT,
        answered_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    try:
        cur.execute("ALTER TABLE test_logs ADD COLUMN extra_flag TEXT")
    except sqlite3.OperationalError:
        pass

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

    # 全7分野・各3単語（計42問）の問題プール
    all_questions_data = [
        # =================================================
        # 1. コンピュータ構成要素（3単語：BLE, CISC, ROM ／ 計6問）
        # =================================================
        ("BLE", "コンピュータ構成要素",
         "IoTで用いられる無線通信技術であり、近距離のIT機器同士が通信する無線PAN(Personal Area Network)と呼ばれるネットワークに利用されるものはどれか。",
         "BLE(Bluetooth Low Energy)", "LTE(Long Term Evolution)", "PLC(Power Line Communication)", "PPP(Point-to-Point Protocol)", "ア"),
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

        # =================================================
        # 2. ソフトウェア（3単語：API, GPL, OSI基本参照モデル ／ 計5問）
        # =================================================
        ("API", "ソフトウェア",
         "OSにおけるAPI(Application Program Interface)の説明として、適切なものはどれか。",
         "アプリケーションがハードウェアを直接操作して、各種機能を実現するための仕組みである。",
         "アプリケーションから、OSが用意する各種機能を利用するための仕組みである。",
         "複数のアプリケーション間でネットワークを介して通信する仕組みである。",
         "利用者の利便性を図るために、各アプリケーションのメニュー項目を統一する仕組みである。", "イ"),
        ("API", "ソフトウェア",
         "パソコンのOSが提供する機能を利用するためのAPIに関する記述のうち、適切なものはどれか。",
         "APIで呼び出されるOSの処理モジュールは、あらかじめそれを利用するプログラムに静的にリンクしておく必要がある。",
         "OSのAPIが提供されない周辺機器は、ユーザープログラムから利用又は制御することはできない。",
         "アーキテクチャの異なるCPU間でも、同じOSとそのAPIを使用することによって、プログラムの互換性を高め、移植時の工数を削減することが可能である。",
         "異なるOS間でもAPIは共通であり、APIだけを使用したプログラムであれば、再コンパイルだけでほかのOSへの移植が可能である。", "ウ"),
        ("GPL", "ソフトウェア",
         "GPLの下で公開されたOSSを使い、ソースコードを公開しなかった場合にライセンス違反となるものはどれか。",
         "OSSとアプリケーションソフトウェアとのインタフェースを開発し、販売している。",
         "OSSの改変を他社に委託し、自社内で使用している。",
         "OSSの入手、改変、販売をすべて自社で行っている。",
         "OSSを利用して性能テストを行った自社開発ソフトウェアを販売している。", "ウ"),
        ("OSI基本参照モデル", "ソフトウェア",
         "OSI基本参照モデルの第3層に位置し、通信の経路選択機能や中継機能を果たす層はどれか。",
         "セション層", "データリンク層", "トランスポート層", "ネットワーク層", "エ"),
        ("OSI基本参照モデル", "ソフトウェア",
         "複数のLANを接続するために用いる装置で、OSI基本参照モデルのデータリンク層のプロトコル情報に基づいてデータを中継する装置はどれか。",
         "ゲートウェイ", "ブリッジ", "リピータ", "ルータ", "イ"),

        # =================================================
        # 3. データベース（3単語：ACID特性, B-treeインデックス, GRANT文 ／ 計6問）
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
        ("ACID特性", "データベース",
         "RDBMSの機能によって実現されるトランザクションの性質はどれか。",
         "ACID特性", "関数従属性", "候補キーの一意性", "データ独立性", "ア"),
        ("B-treeインデックス", "データベース",
         "“売上”表への次の検索処理のうち、B-treeインデックスよりもハッシュインデックスを設定した方が適切なものはどれか。ここで、インデックスを設定する列を＜＞内に示す。\n\n売上（伝票番号、売上年月日、商品名、利用者ID、店舗番号、売上金額）",
         "売上金額が1万円以上の売上を検索する。＜売上金額＞",
         "売上年月日が今月の売上を検索する。＜売上年月日＞",
         "商品名が’DB’で始まる売上を検索する。＜商品名＞",
         "利用者IDが’1001’の売上を検索する。＜利用者ID＞", "エ"),
        ("GRANT文", "データベース",
         "表に対するSQLのGRANT文の説明として、適切なものはどれか。",
         "パスワードを設定してデータベースへの接続を制限する。",
         "ビューを作成して、ビューの基となる表のアクセスできる行や列を制限する。",
         "表のデータを暗号化して、第三者がアクセスしてもデータの内容が分からないようにする。",
         "表の利用者に対し、表への問合せ、更新、追加、削除などの操作権限を付与する。", "エ"),
        ("GRANT文", "データベース",
         "RDBMSにおいて、特定の利用者だけに表を更新する権限を与える方法として、適切なものはどれか。",
         "CONNECT文で接続を許可する。",
         "CREATE ASSERTION文で表明して制限する。",
         "CREATE TABLE文の参照制約で制限する。",
         "GRANT文で許可する。", "エ"),

        # =================================================
        # 4. ネットワーク（3単語：ARP, DHCP, DNS ／ 計7問）
        # =================================================
        ("ARP", "ネットワーク",
         "TCP/IPネットワークにおけるARPの説明として、適切なものはどれか。",
         "IPアドレスからMACアドレスを得るプロトコルである。",
         "ネットワークにおける誤り制御のためのプロトコルである。",
         "ゲートウェイ間のホップ数によって経路を制御するプロトコルである。",
         "端末に対して動的にIPアドレスを割り当てるためのプロトコルである。", "ア"),
        ("ARP", "ネットワーク",
         "通信を要求したPCに対し、ARPの仕組みを利用して実現できる通信可否の判定方法のうち、最も適切なものはどれか。",
         "PCにインストールされているソフトウェアを確認し登録されているソフトウェアだけがインストールされている場合に通信を許可する。",
         "PCのMACアドレスを確認し、事前に登録されているMACアドレスである場合だけ通信を許可する。",
         "PCのOSのパッチ適用状況を確認し、最新のパッチが適用されている場合だけ通信を許可する。",
         "PCのマルウェア対策ソフトの定義ファイルを確認し、最新になっている場合だけ通信を許可する。", "イ"),
        ("ARP", "ネットワーク",
         "IPv4においてIPアドレスからMACアドレスを取得するために用いるプロトコルはどれか。",
         "ARP", "DHCP", "ICMP", "RARP", "ア"),
        ("DHCP", "ネットワーク",
         "DHCPの説明として、適切なものはどれか。",
         "IPアドレスの設定を自動化するためのプロトコルである。",
         "ディレクトリサービスにアクセスするためのプロトコルである。",
         "電子メールを転送するためのプロトコルである。",
         "プライベートIPアドレスをグローバルIPアドレスに変換するためのプロトコルである。", "ア"),
        ("DHCP", "ネットワーク",
         "LANに接続されたパソコンに対して、そのIPアドレスをパソコンの起動時などに自動設定するために用いるプロトコルはどれか。",
         "DHCP", "DNS", "FTP", "PPPoE", "ア"),
        ("DNS", "ネットワーク",
         "TCP/IPネットワークでDNSが果たす役割はどれか。",
         "PCやプリンターなどからのIPアドレス付与の要求に対し、サーバに登録してあるIPアドレスの中から使用されていないIPアドレスを割り当てる。",
         "サーバにあるプログラムを、サーバのIPアドレスを意識することなく、プログラム名の指定だけで呼び出すようにする。",
         "社内のプライベートIPアドレスをグローバルIPアドレスに変換し、インターネットへのアクセスを可能にする。",
         "ドメイン名やホスト名などとIPアドレスとを対応付ける。", "エ"),
        ("DNS", "ネットワーク",
         "TCP/IPネットワークでホスト名をIPアドレスに変換する機能を提供するものはどれか。",
         "ARP", "DHCP", "DNS", "SNMP", "ウ"),

        # =================================================
        # 5. セキュリティ（3単語：DMZ, PKI, WAF ／ 計5問）
        # =================================================
        ("DMZ", "セキュリティ",
         "1台のファイアウォールによって、外部セグメント、DMZ、内部セグメントの三つのセグメントに分割されたネットワークがある。このネットワークにおいて、Webサーバと、重要なデータをもつデータベースサーバから成るシステムを使って、利用者向けのサービスをインターネットに公開する場合、インターネットからの不正アクセスから重要なデータを保護するためのサーバの設置方法のうち、最も適切なものはどれか。ここで、ファイアウォールでは、外部セグメントとDMZとの間及びDMZと内部セグメントとの間の通信は特定のプロトコルだけを許可し、外部セグメントと内部セグメントとの間の直接の通信は許可しないものとする。",
         "WebサーバとデータベースサーバをDMZに設置する。",
         "Webサーバとデータベースサーバを内部セグメントに設置する。",
         "WebサーバをDMZに、データベースサーバを内部セグメントに設置する。",
         "Webサーバを外部セグメントに、データベースサーバをDMZに設置する。", "ウ"),
        ("DMZ", "セキュリティ",
         "化学製品を製造する化学プラントに、情報ネットワークと制御ネットワークがある。この二つのネットワークを接続し、その境界に、制御ネットワークのセキュリティを高めるためにDMZを構築し、制御ネットワーク内の機器のうち、情報ネットワークとの通信が必要なものをこのDMZに移した。DMZに移した機器はどれか。",
         "温度、流量、圧力などを計測するセンサー",
         "コントローラーからの測定値を監視し、設定値（目標値）を入力する操作端末",
         "センサーからの測定値が設定値に一致するように調整するコントローラー",
         "定期的にソフトウェアをアップデートする機器に対して、情報ネットワークから入手したアップデートソフトウェアを提供するパッチ管理サーバ", "エ"),
        ("PKI", "セキュリティ",
         "PKIにおける認証局が、信頼できる第三者機関として果たす役割はどれか。",
         "利用者からの要求に対して正確な時刻を返答し、時刻合わせを可能にする。",
         "利用者から要求された電子メールの本文に対して、デジタル署名を付与する。",
         "利用者やサーバの公開鍵を証明するデジタル証明書を発行する。",
         "利用者やサーバの秘密鍵を証明するデジタル証明書を発行する。", "ウ"),
        ("WAF", "セキュリティ",
         "WAFの説明はどれか。",
         "Webサイトに対するアクセス内容を監視し、攻撃とみなされるパターンを検知したときに当該アクセスを遮断する。",
         "Wi-Fiアライアンスが認定した無線LANの暗号化方式の規格であり、AES暗号に対応している。",
         "様々なシステムの動作ログを一元的に蓄積、管理し、セキュリティ上の脅威となる事象をいち早く検知、分析する。",
         "ファイアウォール機能を有し、マルウェア対策機能、侵入検知機能などの複数のセキュリティ機能を連携させ、統合的に管理する。", "ア"),
        ("WAF", "セキュリティ",
         "WAF(Web Application Firewall)を利用する目的はどれか。",
         "Webサーバ及びアプリケーションに起因する脆弱性への攻撃を遮断する。",
         "Webサーバ内でワームの侵入を検知し、ワームの自動駆除を行う。",
         "Webサーバのコンテンツ開発の結合テスト時にアプリケーションの脆弱性や不整合を検知する。",
         "Webサーバのセキュリティホールを発見し、OSのセキュリティパッチを適用する。", "ア"),

        # =================================================
        # 6. システム開発技術（3単語：DFD, E-R図, UML ／ 計7問）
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
        ("UML", "システム開発技術",
         "システム開発において、UMLで用いられる図式はどれか。",
         "DFD", "E-R図", "クラス図", "流れ図", "ウ"),
        ("UML", "システム開発技術",
         "業務プロセスのモデリング表記法として用いられ、複数のモデル図法を体系化したものはどれか。",
         "DFD", "E-R図", "UML", "状態遷移図", "ウ"),

        # =================================================
        # 7. 企業活動（3単語：BCP, BI, OC曲線 ／ 計6問）
        # =================================================
        ("BCP", "企業活動",
         "システム障害を想定した事業継続計画(BCP)を策定する場合、ビジネスインパクト分析での実施事項はどれか。",
         "BCPの有効性を検証するためのテストを実施する。",
         "情報システム障害時の代替手順と復旧手順について関係者を集めて教育する。",
         "情報システムに関する内外の環境の変化を踏まえてBCPの内容を見直す。",
         "情報システムに許容される最大停止時間を決定する。", "エ"),
        ("BCP", "企業活動",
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
        ("OC曲線", "企業活動",
         "抜取り検査において、ある不良率のロットがどれだけの確率で合格するかを知ることができるものはどれか。",
         "OC曲線", "ゴンペルツ曲線", "バスタブ曲線", "ロジスティック曲線", "ア"),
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
    st.session_state.major_type = "-"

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
# 4. ログイン画面（被験者IDのみ）
# ---------------------------------------------------------
if not st.session_state.logged_in:
    st.markdown('<h1 translate="no">📝 基本情報技術者試験 効果検証システム</h1>', unsafe_allow_html=True)
    st.subheader("被験者ログイン")
    
    col1, _ = st.columns([1.2, 1])
    with col1:
        input_uid = st.text_input("被験者ID：", placeholder="例: user01")
        
        if st.button("ログインして評価テストに進む", type="primary"):
            uid = input_uid.strip()
            if uid:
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
                """, (uid, uid, uid))
                conn.commit()
                conn.close()
                
                st.session_state.logged_in = True
                st.session_state.user_id = uid
                st.session_state.user_name = uid
                st.session_state.major_type = "-"
                
                logger.info(f"TEST_USER_LOGIN: user_id={uid}")
                st.rerun()
            else:
                st.error("被験者IDを入力してください。")
    st.stop()

# ---------------------------------------------------------
# 5. サイドバー（常時表示・点数は非表示）
# ---------------------------------------------------------
with st.sidebar:
    st.markdown(f'<div translate="no">👤 被験者ID: <b>{st.session_state.user_id}</b></div>', unsafe_allow_html=True)
    st.markdown("---")
    
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT test_type FROM test_results WHERE user_id = ?", (st.session_state.user_id,))
    completed_tests = {row[0] for row in cur.fetchall()}
    conn.close()

    st.subheader("📊 受験ステータス")
    pre_status = "✅ 完了" if "事前テスト" in completed_tests else "❌ 未受験"
    post_status = "✅ 完了" if "事後テスト" in completed_tests else "❌ 未受験"
    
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
    事後テストの場合は、事前テストで出題された問題を完全に除外し、
    単語の重複も可能な限り回避する。
    """
    conn = get_db()
    cur = conn.cursor()

    used_q_ids = set()
    used_terms = set()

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

        # 1. 事前テストで出題済みの問題IDを完全に除外
        valid_candidates = [q for q in candidates if q[0] not in used_q_ids]
        if len(valid_candidates) < quota:
            valid_candidates = candidates

        picked = []
        picked_ids = set()
        picked_terms_this_test = set()
        shuffled = valid_candidates.copy()
        random.shuffle(shuffled)

        # 2. まずは「事前テストと単語が被らない」かつ「今回のテスト内でも単語が被らない」問題を優先選出
        for q in shuffled:
            if len(picked) < quota and q[1] not in used_terms and q[1] not in picked_terms_this_test:
                picked.append(q)
                picked_ids.add(q[0])
                picked_terms_this_test.add(q[1])

        # 3. まだ枠が埋まらない場合は「今回のテスト内で単語が被らない」別問題から補充
        if len(picked) < quota:
            for q in shuffled:
                if len(picked) < quota and q[0] not in picked_ids and q[1] not in picked_terms_this_test:
                    picked.append(q)
                    picked_ids.add(q[0])
                    picked_terms_this_test.add(q[1])

        # 4. それでも枠が埋まらない場合は、問題IDが重複しない残りから補充
        if len(picked) < quota:
            for q in shuffled:
                if len(picked) < quota and q[0] not in picked_ids:
                    picked.append(q)
                    picked_ids.add(q[0])

        selected_questions.extend(picked)

    conn.close()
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
        extra_flag = a_data.get("extra_flag", "なし")
        
        is_corr = 1 if selected_choice == c_ans.strip() else 0
        if is_corr:
            correct_count += 1
            
        cur.execute("""
        INSERT INTO test_logs (user_id, test_type, question_id, term_name, sub_category, selected_choice, correct_ans, is_correct, extra_flag)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (st.session_state.user_id, test_type, q_id, q_term, q_sub_cat, selected_choice, c_ans, is_corr, extra_flag))

        detail_csv_rows.append([
            now_str,
            st.session_state.user_id,
            st.session_state.user_name,
            test_type,
            q_sub_cat,
            q_term,
            selected_choice,
            c_ans.strip(),
            "○" if is_corr else "×",
            extra_flag
        ])
    
    acc_rate = (correct_count / total) * 100
    cur.execute("""
    INSERT INTO test_results (user_id, test_type, score, total_questions, accuracy_rate)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT(user_id, test_type) DO UPDATE SET score=?, accuracy_rate=?, completed_at=CURRENT_TIMESTAMP
    """, (st.session_state.user_id, test_type, correct_count, total, acc_rate, correct_count, acc_rate))
    
    conn.commit()
    conn.close()

    append_csv_to_github(
        "test_logs.csv",
        detail_csv_rows,
        ["解答日時", "学籍番号_ID", "アカウント名", "テスト種別", "分野", "対象用語", "選択解答", "正解", "正誤", "自己申告フラグ"]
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
            st.success("✅ 受講済み")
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
            st.success("✅ 受講済み")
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
        prev_data = st.session_state.test_user_answers.get(idx, {})
        already_selected = prev_data.get("selected_choice", None)
        default_index = [c[0] for c in choices].index(already_selected) if already_selected else 0

        user_choice = st.radio("選択肢：", choices, index=default_index, key=f"test_radio_{idx}")
        selected_char = user_choice[0]

        st.markdown("---")
        if test_type == "事前テスト":
            checkbox_label = "🤔 わからないが勘で回答した"
            flag_value = "勘で回答"
        else:
            checkbox_label = "📖 この単語はシステムで学習できていない"
            flag_value = "未学習単語"

        already_checked = (prev_data.get("extra_flag", "なし") == flag_value)
        is_checked = st.checkbox(checkbox_label, value=already_checked, key=f"test_flag_{test_type}_{idx}")
        current_flag = flag_value if is_checked else "なし"

        st.markdown("")
        col_prev, col_next = st.columns([1, 1])
        
        with col_prev:
            if idx > 0:
                if st.button("⬅️ 前の問題へ"):
                    st.session_state.test_user_answers[idx] = {
                        "q_id": q_id, "term": q_term, "sub_cat": q_sub_cat,
                        "selected_choice": selected_char, "correct_ans": c_ans,
                        "extra_flag": current_flag
                    }
                    st.session_state.test_index -= 1
                    st.rerun()

        with col_next:
            btn_label = "次の問題へ ➔" if (idx + 1) < total else "テストを提出する 🏁"
            if st.button(btn_label, type="primary"):
                st.session_state.test_user_answers[idx] = {
                    "q_id": q_id, "term": q_term, "sub_cat": q_sub_cat,
                    "selected_choice": selected_char, "correct_ans": c_ans,
                    "extra_flag": current_flag
                }
                
                if (idx + 1) < total:
                    st.session_state.test_index += 1
                    st.rerun()
                else:
                    save_and_submit_test(test_type, total)
                    st.rerun()

elif st.session_state.test_mode == "RESULT_VIEW":
    test_type = st.session_state.current_test_type
    st.title(f"✅ {test_type} 提出完了")
    st.success(f"{test_type}の解答を送信しました。ご協力ありがとうございました。")
    st.info("※ テストの採点結果や正誤は、実験の公平性を保つため非表示となっています。")

    if st.button("🏠 ホームへ戻る", type="primary"):
        st.session_state.test_mode = "HOME"
        st.rerun()
