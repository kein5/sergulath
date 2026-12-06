# アプリのプロファイル

SERGULATH が1つのアプリについて知る必要のある事柄（プロセス名、インストール先、オーバーレイのキー、ボタンの名前）は、アプリごとに1つの TOML ファイルである**プロファイル**に置きます。コマンド側は汎用のままにして、アプリ固有の事実はプロファイルが持ちます。

同梱されているプロファイルは [ASTAROT](https://github.com/kein5/astarot) 用の `astarot`（`sergulath/profiles/astarot.toml`）の1件だけです。下記のスキーマの実例として最も完全なものでもあります。

## 自分のプロファイルを使う

雛形をコピーして書き換えます：

```sh
cp examples/myapp-profile.toml ./myapp.toml
# ./myapp.toml を編集し、MYAPP / myapp のプレースホルダーを置き換える
```

あとは、`--profile` を取るコマンドに**ファイルのパス**を渡します：

```sh
sergulath overlay --profile ./myapp.toml            # アプリのオーバーレイ（有無、表示、アルファ）
sergulath overlay --profile ./myapp.toml --save records/overlays
sergulath app --profile ./myapp.toml status
sergulath watch --overlay MYAPP0                    # watch はオーバーレイのキーを直接指定（--profile 不要）
```

`--profile` の値が実在するファイルを指していればそのファイルを読み、そうでなければ同梱プロファイルの名前として探します。`sergulath profiles` に出るのは同梱分だけです。

## 最小のプロファイル

読み取りだけの `overlay` コマンドに必要なのは `[app]` と `[overlays]` だけです：

```toml
name = "My App"

[app]
process = "myapp.exe"
exe = "%LOCALAPPDATA%\\MyApp\\myapp.exe"
main_window_title = "My App"

[overlays]
MYAPP0 = "main overlay"
MYAPP1 = "secondary overlay"
```

各項目の調べ方：

- `process`：タスクマネージャーや `ps` で見るプロセス名。Linux では Windows 表記（小文字化し、`.exe` を付けた形）で比較するので、`myapp.exe` と書けば Linux の `myapp` というプロセスにも合います。
- `exe`：アプリのインストール先。Windows では `%LOCALAPPDATA%` などの環境変数が展開され、`~` は両 OS で使えます。AppImage や展開しただけのビルドは、実行ごとに `--exe` か環境変数 `SERGULATH_APP_EXE` で渡せます。
- `main_window_title`：アプリのメイン画面のタイトル。
- `[overlays]`：アプリがオーバーレイを作るとき OpenVR に渡すキー（`IVROverlay::CreateOverlay`）を、アプリの順序で、短い説明とともに。アプリがオープンソースならコードからキーを探せます。そうでなければ、アプリを動かしながらオーバーレイを一覧し、大きさと位置で対応づけます（`sergulath overlay --placement`）。

## スキーマ

トップレベル：

| キー | 型 | 使うコマンド | 意味 |
|---|---|---|---|
| `name` | 文字列 | `profiles` | アプリの表示名。 |

`[app]`（アプリ自体）：

| キー | 型 | 必要なコマンド | 意味 |
|---|---|---|---|
| `process` | 文字列 | `app`、`soak`、`upgrade`、`caption` | 現在のプロセス名。 |
| `legacy_process` | 文字列のリスト | 同上 | 改名後の旧プロセス名。 |
| `exe` | 文字列 | `app start`、`caption`、`upgrade` | 実行ファイルのインストール先。 |
| `legacy_exe` | 文字列のリスト | 同上 | 旧版のインストール先。`exe` が無ければ順に試す。 |
| `main_window_title` | 文字列 | `app`、`caption` | メイン画面のタイトル。 |
| `log` | 文字列 | `logs` | アプリのログファイル。 |
| `legacy_log` | 文字列のリスト | `logs` | 旧版のログの場所。 |
| `other_windows` | リストの表 | `app press`、`caption` | ボタンを探す対象の、メイン画面以外のトップレベル画面。役割ごと：`settings = ["Settings", "設定"]`（UI言語ごとのタイトル）。 |
| `check_settings` | 表 | `app start --fresh`、`upgrade` | 確認用に隔離した設定フォルダーへ最初に入れる設定。初回設定なしで確認を始められるようにするもの。キーはアプリ自身の設定名。 |

どの表にも `[<表>.windows]` か `[<表>.linux]` のサブテーブルを置けます。読み込み時に、動いている OS の値が表自身の値に上書きされ、サブテーブルは取り除かれます。同梱プロファイルは Linux のインストール先とログの場所に `[app.linux]` を使っています。

任意の節：

| 節 | 使うコマンド | 中身 |
|---|---|---|
| `[overlays]` | `overlay`、`soak`、`suite` | オーバーレイのキー＝説明。アプリの順序で。 |
| `[legacy_overlays]` | `overlay --legacy` | 同じく、旧版のキー。 |
| `[captions]` | `caption` | `one = "KEY"` と `multi = "KEY"`：1行字幕と複数行字幕がどのオーバーレイか。 |
| `[ui.<言語>]` | `caption sample`、`app press` | その UI 言語でのボタンのアクセシビリティ名。アプリの表示どおり正確に。`open_settings`、`page`、`details_prefix`（この文字列で始まる名前）、`tab_one`、`tab_multi`、`sample_start`、`sample_stop`、`back`、`close_settings`。コマンドが実際にたどる名前だけでよい。 |
| `[overlay_pixels]` | `overlay --save` | `bgra = ["KEY", ...]`：SteamVR が画素を BGRA で返すオーバーレイ。生の画素で設定されたオーバーレイは RGBA で、記載は要らない。 |
| `[laser]` | `overlay press` | `pitch_up_deg`：アプリのレーザーがコントローラーの先端から何度上を向くか。 |
| `[buttons.<キー>]` | `overlay press --button` | ボタン名＝`[u, v]`。そのオーバーレイ上の位置を、左と上から 0..1 で。 |
| `[upgrade]` | `upgrade` | 更新チャネルと配布物の情報。**実質 ASTAROT 専用**（実装が ASTAROT の配布形式を前提にしている。下記参照）。 |

## まだ ASTAROT 固有な部分

プロファイルに何を書いても、次の2点は現状 ASTAROT を前提にしています：

- `sergulath upgrade` は `[upgrade]`（`repository`、`package_asset`、`legacy_package_assets`、`installer_asset`、`stable_manifest`、`beta_manifest`、`models_dir`、`registry_keys`、`base_version`、`sentinel_settings`）を読むものの、確認自体が ASTAROT の NSIS インストーラーの配置（`.upd/new`、`.upd/old`）をなぞり、Linux の版を `build-manifest.json` から読み、プロファイルに無い項目は ASTAROT の既定値（`kein5/astarot`、`ASTAROT.zip`、基準版 `0.6.0`）に落ちます。`upgrade` は ASTAROT 用のコマンドとして扱ってください。
- `app start --settings-dir` の設定フォルダーの隔離は、ASTAROT 自身の環境変数（`ASTAROT_CONFIG_DIR`、`ASTAROT_DATA_DIR`、旧表記の `VRCT_*`、加えて `WEBVIEW2_USER_DATA_FOLDER`）で行います。他のアプリでは、そのアプリがそれらの変数を読まない限り効かず、起動したアプリは通常の設定を使うことになります。「アプリ自身の設定には触らない」という原則が保証されるのは ASTAROT の場合だけです。

それ以外（`overlay`、`watch`、`view`、`steamvr`、`settings`、`chaperone`、`driver`、`controller`、`hmd`、`asr`、`tts`、`audio`）は、プロファイル自体が不要か、上記の節だけを読みます。
