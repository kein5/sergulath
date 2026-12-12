<p align="center">
  <img src="images/sergulath.svg" width="112" alt="">
</p>

<h1 align="center">SERGULATH</h1>

<p align="center"><strong>実機や仮想ヘッドセットで SteamVR のオーバーレイを撮影し、コマンドラインから検証できます。</strong></p>

<p align="center">
  <a href="https://github.com/kein5/sergulath/actions/workflows/tests.yml?query=branch%3Adevelop"><img src="images/ci.svg" alt="CI · Tests on develop"></a>
  <a href="../LICENSE"><img src="images/license.svg" alt="License · MIT"></a>
  <a href="https://github.com/kein5/sergulath/releases/tag/v0.1.0"><img src="images/release.svg" alt="Release · v0.1.0"></a>
  <a href="#linux"><img src="images/platform.svg" alt="CLI · Windows and Linux"></a>
</p>

<div align="center">

[特長](#特長) · [クイックスタート](#クイックスタート) · [コマンド一覧](#コマンド一覧) · [ドキュメント](#ドキュメント) · [English](../README.md)

</div>

![仮想ヘッドセットのウィンドウ（両目）。ASTAROT の1行字幕（頭の前）と複数行字幕（仮想の左手）。誰もヘッドセットをかぶっていない](images/captures/headset-view-virtual-hmd-astarot-captions.png)

*`sergulath view save --headset` で保存した仮想ヘッドセットの両眼映像。頭の前に ASTAROT の 1 行字幕、左コントローラーに複数行字幕が出ています。装着者はいません。Windows 11 · SteamVR 2.19.6 · 2026-12-01*

## 特長

- **オーバーレイを調べる。** 表示状態、透明度、位置を確認し、画素を直接保存したり、ヘッドセットの映像から切り出したりできます。
- **同じ操作を繰り返す。** SteamVR の仮想ヘッドセットと左右の仮想コントローラーで、手首のランチャーを押せます。
- **追跡が途切れた時間を調べる。** 機器の追跡状態やオーバーレイの変化を JSON Lines で記録し、後からオフラインで集計できます。
- **E2E テストを実行する。** 音声認識と読み上げの代替サーバーから用意した字幕やテスト音を送り、モデルをダウンロードせずに確認できます。

現在は**開発段階 2** です。試作中の機能は[コマンド一覧](#コマンド一覧)に明記しています。最初に検証した実機は Steam Frame です。Linux での SteamVR の動作確認範囲は [Linux](#linux) を参照してください。

## 実測ハイライト

| 結果 | 確認したこと | 検証記録 |
|---|---|---|
| **12/12 回** | 仮想ヘッドセットで 2 回に分けて ASTAROT のログボタンを押し、毎回パネルの表示が切り替わりました。 | [ランチャー · 11/23](reference-comparison.md#sergulath-の現状-2) |
| **480×42 px** | 1920 × 1080 のウィンドウで、左目の映像に 1 行字幕全体が収まりました。 | [両眼映像 · 11/23](checks/headset-view.md#measured-2026-11-23-this-windows-pc-steamvr-2194-astarot-060-beta2-with-its-own-settings) |
| **21 件成功** | ASTAROT の全 26 件を `--slow` なしで実行。未対応 1 件、手動 1 件、スキップ 3 件で、失敗とエラーは 0 件でした。 | [E2E · 11/27](checks/e2e-suite.md#the-settings-window-2026-11-27) |

いずれも 2026 年に Windows で行った個別の検証結果です。字幕の寸法は冒頭の画像より前の検証で測定しました。

## クイックスタート

Windows または Linux で Python 3.11 以降を使います。プロファイルの一覧表示とケースの実行計画の確認には SteamVR は不要です。実機での検証や仮想機器の利用前に[必要なもの](#必要なもの)と[守ること](#守ること)を確認してください。

最初のリリース [v0.1.0](https://github.com/kein5/sergulath/releases/tag/v0.1.0)（2026-12-01）は、ソースだけの配布です。そのソースアーカイブか、このリポジトリの clone からインストールします。clone は既定のブランチ `develop` になるので、リリースの版を使うときは `git checkout v0.1.0` で切り替えます。仮想コントローラーのドライバーはソースからビルドします（`sergulath driver build`）。PyPI のパッケージはまだありません。

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .
```

Windows で音声も記録する場合は、代わりに `pip install ".[audio]"` で PyAudioWPatch も入れます。Linux では[システムのツール](#linux)を使います。

```sh
sergulath profiles
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
```

出力の `planned     virtual    E16` が対象のケースです。準備や終了処理は一覧に表示されるだけで、実行されません。例は `develop` に対応しています。

### セッションを記録する

最初に SteamVR の状態を確認します。機器の記録を始める前に Steam から SteamVR を起動してください。`--frame` を使う場合は先に [SSH を設定](frame-setup.ja.md)してください。

```sh
sergulath steamvr status                   # SteamVR が動いているか、状態ウィンドウ、版、ヘッドセットとコントローラーの状態

# ヘッドセットとコントローラーを1分ごとに20分間（21回）記録する（接続、位置の有無、追跡の状態、ヘッドセットの活動の状態）
sergulath watch --csv records/watch.csv

# 同じ記録に加えて、Steam Frame が自分の画面（「プレイエリア外」のカメラの画面など）を出しているかも SSH で読む
sergulath watch --frame

# 1 回分を保存し、後からオフラインで集計する。PC 側だけを記録する場合は --frame を外す
sergulath watch --frame --format json > watch.jsonl
sergulath watch summary --input watch.jsonl

# アプリのオーバーレイの有無、表示、透明度、幅を表示する。--save を付けると画素も PNG で保存する
sergulath overlay --profile astarot --save records/overlays
# --placement：各オーバーレイが何に付いているか（頭、どちらの手、部屋）と、その結果どこにあるか
sergulath overlay --placement
# 手首のランチャーを時間で追う：装着中に手に付いて、見えるようになるか
sergulath watch --count 120 --interval 1 --overlay ASTAROT3

# 組み合わせの例：複数行の字幕のオーバーレイが、いま表示されているか
sergulath overlay --format json | jq -e 'select(.key == "ASTAROT1") | .visible'
```

![ASTAROT の複数行字幕オーバーレイの画素](images/captures/overlay-save-astarot1-multiline-caption.png)

*オーバーレイ1枚の画素を `sergulath overlay --save` で保存したもの（ASTAROT1、複数行字幕）。*

### 記録の集計結果を読む

`overlay` の一覧取得は読み取りだけですが、`overlay press` はコントローラーの入力を送ることがあります。`watch`、`profiles`、`caption check` は読み取りだけをします。`caption sample` はアプリ自身のサンプルのボタンを押します。計測時の `watch` と `overlay` は、起動済みの SteamVR にバックグラウンドの OpenVR クライアントとして接続します。`watch summary` は保存済みの JSON Lines ファイルだけを読みます。UTF-8 と BOM 付き UTF-16 に対応し、Windows PowerShell 5.1 でリダイレクトした記録も読めます。CSV には Frame とオーバーレイの追加行が入りません。

HMD の `pose_valid=false` が続く区間ごとに、最初と最後の標本番号と時刻を表示します。どの出力元の行も含めて、0 から記録上の最大番号までのうち、HMD 行のない番号を欠測と数え、そこで区間を切ります。末尾に全行が欠けた標本がいくつあるかは推定できません。機器が 1 台もないときは、計測時の `watch` が追加行に番号 0 と空の時刻を付けるため、複数回分が同じ番号にまとまります。スタンバイと Frame の取得失敗（SSH、初期化、インターフェース取得のエラー）は標本番号ごとにそれぞれ 1 回まで数えます。個別のオーバーレイが見つからない場合は取得失敗に含めません。同時に起きた事象の因果関係は推定しません。

`--format json` では区間ごとに `invalid_pose` を 1 行ずつ出し、最後に `summary` を 1 行出します。終了コードは 0 が集計完了、1 が HMD 標本なし、2 が不正形式（途中で切れた JSON 行を含む）、4 がファイル障害です。

記録には部屋やデスクトップ、ファイルの名前が写ることがあります。`records/` は git の管理から外しています。

### 人が PC の前にいなくても字幕を確かめる

アプリと SteamVR が動いていれば使えます。アプリがトレイにいても、手で何かを開く必要はありません。そのときは `caption sample start` が `SERGULATH_APP_EXE` の実行ファイル（確認するアプリのもの。インストール済みでもそうでなくても）を起動してメイン画面を出します。この変数が無いと何も起動せず、終了コード 2 で止まります。プロファイルのインストール先が、動いているのとは別のビルドかもしれないからです。

```sh
sergulath caption sample start              # メイン画面を出し、字幕の設定のページを開き、アプリのサンプルを始める
sergulath caption check --view records/caption.png   # 一行の字幕のオーバーレイが表示され、描かれていれば終了コード0
sergulath caption sample start --line multi # 複数行の字幕で同じことをする（左手に付く）
sergulath caption check --line multi
sergulath caption sample stop               # サンプルを止め、設定のウィンドウを閉じる
```

仕組み：アプリの実行ファイルをもう一度起動すると、動いているアプリに引き継がれ、そのアプリがメイン画面を出します（アプリは1つのまま）。そのあと、Windows の UI Automation（Linux では AT-SPI）でボタンをアクセシビリティ上の名前で押します。名前はプロファイルに UI の言語ごとに書いてあります（ASTAROT は `[ui.ja]`）。名前はまずメイン画面で探し、なければアプリのほかのウィンドウ（`[app.other_windows]`）で探します。ASTAROT 0.7.0-beta.3 からは、設定が「ASTAROTの設定」という別のウィンドウで開きます。`caption sample stop` と `app home` は、そのウィンドウを「設定を閉じる」ボタンで閉じます。サンプルはアプリ自身の機能で、設定のページを開いている間、字幕を1秒ごとに送ります。設定は変えません。`caption check` は字幕のオーバーレイが表示中で、透明でなく（字幕は最後の行から数秒で消えます）、描かれているかを読みます。VR表示に字幕が映るのは、ヘッドセットが位置を出している間だけです。机に置いた Steam Frame は位置を見失って VR表示が一色になり、`--view` はそれを空の画像として記録します。誰もかぶらずに字幕を見るには、仮想のヘッドセットの映像から切り出します（[人がかぶらない確認](#人がかぶらない確認)）。

## コマンドラインを中心にする

SERGULATH はコマンドラインの道具です。できることはすべて `sergulath` のサブコマンドにし、手で打っても、スクリプトや CI、ほかのエージェントから呼んでも使えるようにします。コマンドどうしはパイプとファイルでつなげます。下にある Python のパッケージ（`sergulath.core`）は何も表示せず、コマンドから呼ぶための部品です。それだけで使う道具としては扱いません。

どのコマンドも次の決まりを守ります。

- データは標準出力に、メッセージは標準エラー出力に出す。
- `--format text`（既定）は人が読むための形。`--format json` は JSON Lines（1行に1件のオブジェクト）で出し、`jq` やほかのコマンドに渡せる。
- 入力を求めたり、入力を待ったりしない。
- 終了コードは `0` が完了、`1` が条件未達または機能を利用できない場合、`2` が使い方の誤り、`3` が SteamVR を利用できない場合、`4` が失敗です。`driver run` と `hmd run` は子コマンドの終了コードを返します。
  - `frame overlays` は、指定したオーバーレイが 1 つも見つからなければ `1`、ヘッドセット側の OpenVR 初期化失敗（`init_error`）で `3`、インターフェース取得失敗（`interface_error`）で `4` を返します。
  - `suite run` はケースの失敗またはエラーで `1` を返します。`--strict-cleanup` を付けると、リセットや終了処理の失敗による `4` がケース失敗の `1` に優先します。指定がなければ、復旧失敗を報告しても終了コードは変わりません。
- 読み取り専用コマンドは SteamVR を起動しません。Steam 経由で起動することがあるのは `steamvr start`、`--restart`、`hmd on/off/run`、`view open/close`、`chaperone restore` や、これらを呼ぶスイートの処理です。
- 結果の保存先は `--csv` や `--save` で指定します。`settings set`、`hmd on`、`view open` は新しい設定を適用する前に、写しを `records/settings/` に自動で保存します。`settings restore` は新しい写しを取らず、使った写しを復元済みにします。

実行でつまずいたときは [docs/troubleshooting.ja.md](troubleshooting.ja.md) を参照してください。

### 環境変数

いくつかの設定は、オプションの代わりに（またはその予備として）環境変数で渡せます：

| 変数 | 役割 |
|---|---|
| `SERGULATH_APP_EXE` | プロファイルの `exe` の代わりに使うアプリの実行ファイル（AppImage や展開しただけのビルドなど）。`--exe` の方が優先されます。隠れたメイン画面を出すとき、`caption sample start` はこれだけを起動します（プロファイルの `exe` は起動しない）。 |
| `SERGULATH_ATSPI_PYTHON` | Linux で、アプリのボタンを押すために使う、AT-SPI バインディングを持つ Python。 |
| `SERGULATH_STATE_DIR` | PC ごとのロックとその状態を置くフォルダー（既定はローカルのアプリデータフォルダー）。 |
| `SERGULATH_OWNER` | この作業フォルダーが PC のロックを持つときの名義（既定はフォルダーのパス）。 |
| `SERGULATH_UPGRADE_FROM` / `SERGULATH_UPGRADE_TO` | `sergulath upgrade check` で `--from` / `--to` が無いときに使う、ローカルの配布ファイルのパス。 |
| `SERGULATH_OPENVR_LIB` | Linux でローカル実行する際の OpenVR フォールバック読み込みに使う `libopenvr_api.so` のパス（ヘッドセット側の環境に設定した場合は `frame` プローブもこれを参照。既定 `/opt/steamvr/bin/linuxarm64/libopenvr_api.so`）。 |
| `SERGULATH_FRAME_OPENVR_LIB` | PC 側からヘッドセット上の `libopenvr_api.so` のパスを明示指定する変数。`sergulath frame` が SSH 越しに `SERGULATH_OPENVR_LIB` として転送するため、PC ローカルの `SERGULATH_OPENVR_LIB` と干渉しません。 |

ほかに3つの名前がありますが、これらは SERGULATH 自身が補助プロセスへ渡すもので、利用者が設定するものではありません：`SERGULATH_UIA`（ボタンを押す補助プロセスへの要求）、`SERGULATH_KEYS` / `SERGULATH_SAVE_DIR`（SSH 越しにヘッドセット上で動くプローブへの受け渡し）。

## オーバーレイを押す

仮想コントローラーのドライバー（`driver/`。Rust で書いた SteamVR のドライバーで、Windows では DLL、Linux では共有ライブラリー）は、SteamVR に左手と右手のコントローラーを出します。SERGULATH は 127.0.0.1 の UDP でそれを動かし、ボタンを押します。ドライバーは UDP の `connect` 命令を受けてデバイスを追加します。`controller connect` のほか、`overlay press`（`--dry-run` を含む）や `controller dashboard close` もこの命令を送ることがあります。

```sh
sergulath driver build --toolchain 1.100.0-x86_64-pc-windows-gnu   # 最初に1回。build/driver/sergulath に置く
# （Linux では `sergulath driver build`。x86-64 は bin/linux64/driver_sergulath.so、ARM64 は bin/linuxarm64/driver_sergulath.so に置く）
sergulath driver register --restart       # SteamVR はドライバーを起動のときに読む。状態の窓から終了し、Steam から起動し直す
sergulath controller connect --hand left
sergulath controller pose --hand left --position -0.2 1.1 -0.4   # ランチャーは左手に付く
sergulath overlay press --overlay ASTAROT3 --button log --dry-run # 狙って、SteamVR 自身の当たり判定を表示する
sergulath overlay press --overlay ASTAROT3 --button log           # トリガーも押す
sergulath driver unregister --restart     # 普段の状態に戻す
# 1つのコマンドのあいだだけ登録する（失敗しても解除する）:
sergulath driver run --restart -- sergulath overlay press --overlay ASTAROT3 --button log
```

`GetControllerState` でボタンを読むアプリ（ASTAROT もそう）には、ドライバーのレガシーの割り当てを通して、トリガー（`k_EButton_SteamVR_Trigger`）、グリップ、アプリケーションメニューが届きます。システムボタンは SteamVR が自分で使います。

2026-11-23 に、机の上に置いてスタンバイになった Steam Frame と SteamVR 2.19.4 で確かめました。ドライバーは Frame のドライバーと並んで読み込まれ、2つのコントローラーには正しい位置と左右の役割が付き、ASTAROT のランチャーは仮想の左手に付きました。ただし SteamVR の `ComputeOverlayIntersection` はどのオーバーレイにも当たりなしを返し、SERGULATH が自分で作った不透明なオーバーレイでも、オーバーレイのアプリとして呼んでも結果は同じです。ASTAROT のレーザーも同じ呼び出しを使うので、この状態では何も押せません。同じ状態で VR View も黒くなります。ドライバーからスタンバイを止めても（`ShouldBlockStandbyMode` を制御する `standby block` は内部の UDP 命令で、公開 CLI にはありません）変わらず、ヘッドセットはどちらでも `idle` でした。ASTAROT には仮想のグリップが届きましたが（ログは `overlay grab: hand 2 grip true hit none`）、レーザーはどこにも当たりませんでした。残る違いは、ヘッドセットの位置が取れないことでした。

仮想のヘッドセット（`sergulath hmd`）を使うと、誰もかぶらずにランチャーを押せます（2026-11-23、同じ PC）。

```sh
sergulath hmd run --with-driver -- python examples/astarot_launcher_e2e.py 6
```

`hmd run` は `steamvr.forcedDriver` と `driver_null.*` の写しを取ってから設定を変え、仮想コントローラーを登録し、SteamVR を Steam から起動し直します。null のヘッドセットは立ち位置の原点に固定した頭の位置を返します。スクリプトはまず SteamVR のダッシュボードを閉じます（ゲームがないと SteamVR が開き、開いているあいだアプリにボタンが届きません）。次に、ランチャーが頭のほうを向くように左手を置き、ランチャーのログのボタンを6回押します。2回の実行で12回とも VR パネルが開閉し、手で試した10回もすべて開閉しました。終わると `hmd run` は設定を戻し、ドライバーを外し、SteamVR を起動し直します。Steam Frame は自動でヘッドセットに戻りました。仮想のヘッドセットを使うあいだ、Frame は SteamVR のヘッドセットではなく、PC からの映像は映りません。押すときはトリガーを 0.3 秒押し続けます。ASTAROT は 0.15 秒の押下を取りこぼし、0.6 秒は長押しになります（ログのボタンでは、ログを呼び戻す動作になります）。

## 人がかぶらない確認

机に置いた Steam Frame は位置を見失い、待機に入り、コントローラーもいっしょに切れます。人の代わりには仮想のヘッドセットとコントローラーを使い、モデルにはその代わりをするサーバーを使います。

| 確かめること | 方法 | 詳しく |
|---|---|---|
| 頭の位置が決まったヘッドセット | `sergulath hmd on --with-driver --window 0 0 1920 1080`（写しを取り、Steam から起動し直す）、`hmd off` | [オーバーレイを押す](#オーバーレイを押す) |
| ヘッドセットに映るもの | `sergulath view save --headset`：仮想のヘッドセットのウィンドウ。両目、シーンとオーバーレイ | [PC から見えるもの](#pc-から見えるもの) |
| かぶった人に見えるとおりのオーバーレイ1つ | `sergulath view save --headset --overlay ASTAROT0`：オーバーレイの位置と較正用の目印から範囲を求めて切り出す。SteamVR が画素を渡さないオーバーレイ（GPU のテクスチャ、待機中のヘッドセット）も読める | [docs/checks/headset-view.md](checks/headset-view.md) |
| 話者名つきの字幕（モデルなし） | `sergulath asr serve`：決めた文を話者のラベル付きで送る speech.cpp の代わりのサーバー | [docs/checks/speaker-names.md](checks/speaker-names.md) |
| 読み上げが仮想マイクに届くか（モデルなし） | `sergulath tts serve` が音で答え、`sergulath audio check` が仮想ケーブルのループバックを聞く | [docs/checks/tts-virtual-mic.md](checks/tts-virtual-mic.md) |
| VR表示とプレイエリア | `sergulath view open` / `close`、`sergulath chaperone show` / `apply` / `restore` | [docs/checks/view-and-chaperone.md](checks/view-and-chaperone.md) |
| アプリの E2E のケースを一度に | `sergulath suite run --cases suites/astarot-e2e.toml`（ASTAROT の 26 件。アプリは専用の設定フォルダーで動かす） | [docs/checks/e2e-suite.md](checks/e2e-suite.md) |

E16 を実行する前に、`plan` で操作の順序を確認できます。`plan` が読むのはケース定義ファイルだけです。同じ指定で `run` を実行すると、ASTAROT を停止・再起動し、SteamVR を仮想ヘッドセットに切り替えます。

```sh
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
sergulath suite run  --cases suites/astarot-e2e.toml --only E16
```

まだ人が要るもの：かぶって位置が取れているヘッドセット（VR表示の字幕、待機からの復帰）、ヘッドセットを持ち上げること（追跡が戻るか）、単体で動くヘッドセットが自分で描く画面。

## SteamVR の電源設定を一時的に変える

SteamVR の消灯を遅らせる、または待機中の描画停止を避けるための試験です。消費電力が増える可能性があります。**消灯した Frame を PC から確実に再点灯させることはできません。** Frame 本体や OS の設定は変更しません。ミラーの更新、追跡の回復、本体の点灯は別々に確認します。

実機を選んで SteamVR を起動し、他の作業を終了して未復元の変更を戻します。まず通常の状態を記録し、次の二つの変更を一つずつ試します。両方の指定もできます。

```sh
sergulath sleep status --format json
sergulath sleep run --duration 900 --screen-timeout 1800 --restart --format json
sergulath sleep run --duration 900 --keep-rendering --restart --format json
sergulath sleep wait --timeout 30 --format json
```

- `status` はファイル上の設定値と復元待ちの写しを読み取ります。キーがない場合（`{"__absent__": true}`）は実効既定値が不明です。
- `run` は SteamVR の利用権を占有し、仮想 HMD の使用中は開始しません。SteamVR を停止し、指定したキーだけを保存して変更し、Steam 経由で再開します。`--screen-timeout` は `power.turnOffScreensTimeout` の秒数、`--keep-rendering` は `power.pauseCompositorOnStandby=false` を指定します。時間は正の有限値で指定します。`--duration` は再開・読み戻し後の試験秒数です。前後の再起動時間は別にかかります。終了時や Ctrl+C では停止後に同じ写しから元の値に戻し、元々ないキーを削除し、再開して読み戻します。終了 0 は試験と復元の完了を示します。
- `wait` は入力を送らず、HMD の接続、姿勢の有効性、追跡 `running_ok`、活動 `user_interaction` がそろえば初回の観測でも終了 0、時間切れは 1 です。本体の点灯は `unknown` のままです。使い方の誤りは 2、必要な SteamVR の未起動は 3、競合・中断・復元失敗は 4 です。

強制終了や復元失敗の後は、元の作業フォルダーで `sergulath lock status`、`sergulath sleep status`、`sergulath settings pending` を確認します。`lock status` の `unverified_pids` は元のプロセスかどうか確認できない PID です。利用権は維持されます。強制解除を検討する前にプロセスと元の作業状況を確認してください。最初の停止時に写しを保存する前に強制終了した場合、試験によるキーの変更はありません。復元待ちがなく SteamVR が停止していれば、`sergulath steamvr start` で起動します。

全セッションで現行版の CLI を使います。旧版の `.guard` ファイルが残っていると表示された場合は、すべての SERGULATH を終了し、使用中でないことを確認してから、表示されたファイルだけを削除して現行版で再試行します。実行中と確認できたコマンドは `lock release --force` でも解除できません。現行版は実行中に OS のファイルロックを保持し、PID が再利用されても終了した処理を識別します。実行中の印がない旧形式の利用権では、元のプロセスの終了を確認してからこのコマンドで未確認の PID だけを外せます。復旧用の予約は残り、外せる PID がなければ終了 4 になります。復元には元の所有者（設定していた場合は同じ `SERGULATH_OWNER`）を使います。

復元待ちの間は、同じフォルダーからの二重復元を含め、他の変更を利用権で防ぎます。試験プロセスの終了を確認し、標準エラーに出た **その試験の写しのパス** を使って `sergulath settings restore --snapshot "FILE" --restart` を実行し、再度状態を確認します。起動に90秒以上かかる場合は、復元コマンドに `--timeout 240` を追加すると、1回の起動を4分まで待てます。写しは元の場所に残してください。復旧時は所有者、写しと設定ファイルのパス、対象キーを確認します。開発初期の写しには所有者情報がありません。予約も失われた場合は元の records/settings フォルダーにある出所の確かな原本だけを使い、`--snapshot` で正確なパスを指定して `--restart` を付けます。書き戻し直後に SteamVR が起動済みと表示された場合は、同じ復元コマンドを再試行します。再開と読み戻しに成功するまで復元待ちが残ります。仮想 HMD の試験は先に `hmd off` で終了し、復元保護は解除しません。

JSON Lines にホスト、UTC 差付き時刻、OS・SERGULATH・取得できた SteamVR の版、対象 HMD、変更前後と復元結果を残します。Frame とアプリの版は別に記録します。`watch` と動く表示の録画を併用し、映像の最終更新時刻を照合します。入力を試す場合は手の識別、`hit_uv`、アプリ側の結果も別途記録します。これらのコマンドは押下操作や本体内の映像確認を行いません。

## コマンド一覧

`sergulath --help` で一覧を、`sergulath overlay --help` などで各コマンドのオプションを確認できます。段階の列は[開発計画](#計画)に対応しています。

| コマンド | 受け持つこと | 段階 |
|---|---|---|
| `sergulath watch` | ヘッドセットとコントローラーの接続、位置の有無、追跡の状態、ヘッドセットの活動の状態を一定の間隔で記録する | 0（済み） |
| `sergulath watch summary` | 保存した JSON Lines から、ヘッドセットの姿勢が無効だった区間をオフラインで集計する | 0（済み） |
| `sergulath overlay` | アプリのオーバーレイを一覧にし、画素を保存する（`IVROverlay::GetOverlayImageData`）。`--placement` で付いている先と位置を読み、`watch --overlay` で時間を追って記録する | 0（済み） |
| `sergulath profiles` / `check` | 同梱のアプリのプロファイル（アプリと版ごとの情報。まず ASTAROT のもの）を一覧にし、指定したコマンドに必要な項目をオフラインで確認する | 0（済み） |
| `sergulath logs` | `vrserver.txt`、`vrcompositor.txt`、アプリのログから1本の時系列を作る（時刻は UTC との差を付けた現地時刻） | 0（済み） |
| `sergulath steamvr status` | SteamVR が動いているか、`vrmonitor` が動いているか、版、ヘッドセットとコントローラーの状態を示す | 0（済み） |
| `sergulath steamvr start` / `wait` / `stop` | SteamVR を Steam から起動し、ヘッドセットの接続（または追跡）を待ち、SteamVR を終了する | 0（済み） |
| `sergulath sleep status` / `run` / `wait` | SteamVR の電源設定を一時的に変え、HMD の追跡状態を観測する | 試作 |
| `sergulath settings show` / `set` / `restore` / `pending` | SteamVR の設定（`section.name=値`）。変える前に対象のキーの写しを取り、キーごとに元に戻す。仮想ヘッドセットがすでに有効なときに取った写し（「before」に `forcedDriver` `null` が入っているもの）には印を付け、`--allow-virtual-before` を付けない限り復元しない | 0（済み） |
| `sergulath view save` / `screenshot` | ヘッドセットに映っているものを保存する。VR表示のウィンドウ（シーンとオーバーレイ）、仮想のヘッドセットのウィンドウ（`--headset`）、SteamVR のスクリーンショット（シーンだけ）のどれか。`--headset --overlay KEY` は SteamVR が画素を渡さないオーバーレイを、仮想のヘッドセットの映像から切り出す。[PC から見えるもの](#pc-から見えるもの)と [docs/checks/headset-view.md](checks/headset-view.md) を参照 | 0（済み） |
| `sergulath caption sample start` / `stop`、`sergulath caption check` | アプリのサンプルの字幕をセッションの側から送り、字幕のオーバーレイが描かれているかを確かめる | 0（済み） |
| `sergulath frame overlays` | 単体で動くヘッドセット自身のシステムのオーバーレイを SSH で読む（状態と、読めるものは画像）。設定は [docs/frame-setup.ja.md](frame-setup.ja.md) | 1（試作） |
| `sergulath view open` / `close` | 人の手なしで VR表示を開き（`steamvr.showMirrorView` の写しを取って SteamVR を起動し直す）、元に戻す。[docs/checks/view-and-chaperone.md](checks/view-and-chaperone.md) を参照 | 1（済み） |
| `sergulath chaperone show` / `apply` / `restore` | プレイエリアを読む。`chaperone_info.vrchap` の写しを取ってから、chaperone の設定 API で大きさ（と壁）を設定する。`restore` でファイルを書き戻す。SteamVR 2.19.4 は「一時的」な反映もファイルに書くので、変更は今の起動のあいだだけでは終わらず、`restore` まで残る | 1（済み） |
| `sergulath driver build` / `register` / `unregister` / `run` / `status` | 仮想コントローラーのドライバー（左手と右手を出す OpenVR のドライバー）。`driver register` の終了後も登録は残るため、`driver unregister` で解除する。`driver run` は終了時に解除を試みる。[オーバーレイを押す](#オーバーレイを押す)を参照 | 2（試作。前倒し） |
| `sergulath controller connect` / `pose` / `button` / `dashboard` | 仮想コントローラーを動かし、ボタンを押す。`pose --show KEY` は、手首のオーバーレイがヘッドセットの正面に来るように手を置く。`dashboard close` は、アプリへのボタンを止める SteamVR のダッシュボードを閉じる | 2（試作） |
| `sergulath overlay press` | オーバーレイの実際の位置と大きさから、仮想コントローラーのレーザーを指定の場所に向けてトリガーを押す | 2（試作） |
| `sergulath hmd on` / `off` / `run` / `status` | 人がかぶらない確認のための仮想のヘッドセット（SteamVR に同梱の null ドライバー）。変える設定の写しを取り、失敗したときも元に戻す。null のヘッドセットの universe に立位のプレイエリアを足すので、SteamVR はルームセットアップを開かない。このプレイエリアは `hmd off` で取り除く | 2（試作） |
| `sergulath asr serve` | speech.cpp の代わりのサーバー（モデルの一覧と Realtime の WebSocket）。決めた文を話者のラベル付きで送り、モデルも音もなしにアプリの字幕の経路を確かめられる。[docs/checks/speaker-names.md](checks/speaker-names.md) を参照 | 2（試作） |
| `sergulath audio devices` / `check` | 音声デバイスを数秒聞き、音量（RMS とピーク、dBFS）としきい値を超えた長さを出す。再生デバイスはループバックで読む（マイクの許可は要らない）。録音デバイスは `--allow-input` のときだけ。[docs/checks/tts-virtual-mic.md](checks/tts-virtual-mic.md) を参照 | 2（済み） |
| `sergulath tts serve` | speech.cpp の代わりのサーバー。読み上げの依頼に音（または WAV）で答え、モデルなしでアプリの音声の経路を確かめられる | 2（済み） |
| `sergulath suite list` / `plan` / `run` | ケース定義ファイル（TOML）から E2E のケースを順に実行し、成功、失敗、エラー、未対応、人手、スキップを数える。ASTAROT の 26 件は `suites/astarot-e2e.toml`。[docs/checks/e2e-suite.md](checks/e2e-suite.md) を参照 | 2（済み） |
| `sergulath lock status` / `release --force --lease-id ID` | この PC で SteamVR を使っているのは誰かを表示する。SteamVR を起動・終了・再起動するコマンドと、ヘッドセット、ドライバー、設定を変えるコマンドは、PC ごとに一つの「利用権」を共有する。別の作業フォルダーからの実行は、相手のコマンドが終わるか、相手の変更（`hmd on`、`view open`、`chaperone apply`、`settings set`）が元に戻るまで、終了コード 4 で断る | 2（試作） |
| `sergulath soak` | 動いているアプリを一定時間（既定 30 分）見守り、プロセスが落ちないこと、ウォームアップ後のプロセスツリーのメモリ使用量が増え続けないこと、指定したオーバーレイが表示され続けることを確かめる（読み取りだけ）。[docs/checks/soak-and-upgrade.md](checks/soak-and-upgrade.md) を参照 | 2（済み） |
| `sergulath upgrade channel` / `check` | **現状は ASTAROT 専用**（NSIS インストーラー、`build-manifest.json`、プロファイルの `[upgrade]` 節など ASTAROT の配布形式を前提にしている）。更新チャネルのマニフェストを確認する（読み取りだけ）、または隔離したフォルダーで旧版（0.6.0）からベータチャネルかローカルの配布ファイルへ更新し、設定とモデルが引き継がれて通常起動できることを確かめる。[docs/checks/soak-and-upgrade.md](checks/soak-and-upgrade.md) を参照 | 2（済み） |
| `sergulath app status` / `start` / `stop` / `press` / `type` / `home` | 確認するアプリ。専用の設定フォルダーで起動し（`--settings-dir`、`--fresh`）、止め、ボタンを名前で押すほか、文字入力やホーム画面への復帰も行う | 2（済み） |

## 計画

段階0ではスクリプトとしてあった道具をコマンドにしました。段階1では実機のヘッドセットを人なしでどこまで確かめられるかを測りました。Steam Frame が待機中だと、SteamVR はオーバーレイの当たり判定を返さず、オーバーレイの画素も渡しません。位置を見失っているあいだは、VR表示も空です。段階2はこの結果から決めました。位置が要るものには仮想の機器を、画素が要るものにはヘッドセットの映像を、モデルが要るものには代わりのサーバーを使い、それらを1つにまとめて走らせる道具を作りました。

## PC から見えるもの

2026-11-22 に、Steam Link でつないだ Steam Frame、SteamVR 2.19.4、VRChat で測りました。ヘッドセットの前に市松模様の試験用のオーバーレイを出して、どの経路に写るかを確かめています。

| 経路 | シーン（アプリの映像） | オーバーレイ（字幕、試験用のオーバーレイ） | ヘッドセット自身の画面（Steam Frame の「プレイエリア外」のカメラの画面） |
|---|---|---|---|
| VR表示のウィンドウ（`sergulath view save`） | 写る | 写る | 写らない。ヘッドセットがその画面を出している間、VR表示は黒くなった |
| SteamVR のスクリーンショットの API（`sergulath view screenshot`） | 写る | 写らない | 写らない |
| オーバーレイの画素（`sergulath overlay --save`） | 写らない | 1つずつ写る。画素で渡されたオーバーレイだけで、ヘッドセットの待機中は写らない | 写らない |
| 仮想のヘッドセットのウィンドウ（`sergulath view save --headset`。1つだけなら `--overlay KEY`。2026-11-23 に測定） | 写る | コンポジターが描いたとおりに写る | 当てはまらない |

単体で動くヘッドセットは、システムの画面をヘッドセットの側で描きます。PC のコンポジターを通らないので、PC 側のどの経路にも写りません。

ヘッドセットの上（Steam Frame に SSH で入り、登録した鍵を使う。`sergulath frame overlays`）：Frame は自分の SteamVR を動かしています（vrserver、vrcompositor、vrdashboard、追跡とカメラの XRService、PC の映像を受ける vrlink、Steam の 2D の画面の gamescope）。「プレイエリア外」の画面は、ヘッドセット上のオーバーレイ `system.systemui`（ボタン「プレイスペース外でカメラを有効にする」）と `XRService-CameraOverlay`（カメラの映像）です。ヘッドセット上のバックグラウンドのクライアントから見た結果は次のとおりです。

| ヘッドセット上の経路 | 結果 |
|---|---|
| オーバーレイの状態（表示、透明度） | どのシステムのオーバーレイでも読める。その画面が出ているかがわかる |
| オーバーレイの画素（`GetOverlayImageData`） | 画素で渡されたオーバーレイだけ読める。`system.systemui`（ボタンを含む UI の画像の寄せ集め）は読める。カメラの映像、ヘッドセットのビュー、Steam の画面は GPU のテクスチャで、エラー24 になる |
| ヘッドセットに映る合成後の画像 | まだ見つかっていない。コンポジターのデバッグ用のコマンド `screenshot_all_request` は受け付けられたが何も書かなかった。Vulkan の取得用のレイヤーを使うには、設定を変えてコンポジターを起動し直す必要があり、読み取りだけのこの道具ではしない |

VR表示にシーンが映るのは、ヘッドセットが位置を出している間だけです。机に置いた Frame が位置を見失う（追跡の状態が `calibrating_out_of_range`）と、ツールバーより下が一色（黒か灰色）になります。そのとき `view save` は画像が空だと報告し、終了コード1で終わります。仮想のヘッドセットでは、SteamVR 2.19.4（2026-11-23）のとき VR表示は黒いままでした。null ドライバーがミラーを渡さなかったためです。SteamVR 2.19.6（2026-12-01、同じ Windows PC）ではシーンと SteamVR のダッシュボードが映り、`view save` は終了コード0で終わりました。`view save --headset` はどちらの版でも仮想のヘッドセットの下で使え、null ヘッドセットに届く映像も写ります。

## 守ること

1. 何もしなければ読み取りだけにする。変えるときは、動作を表す語かオプションを明示して指定する。
2. SteamVR の設定やプレイエリアに新しい値を適用する前に写しを取る。`hmd run` は失敗時も終了時に復元を試みる。手動の変更は対になる操作（`hmd off`、`settings restore`、`view close`、`chaperone restore`）まで残る。
3. `driver register` の終了後も仮想コントローラーのドライバーは登録されたままになる。`driver register` には `driver unregister`、`hmd on` には `hmd off` を対にして使う。登録状態は `sergulath driver status` で確認する。
   - `driver run` は登録処理が成功すると、終了時に登録解除を試みる。もともと登録済みだった場合や、登録後に SteamVR の再起動が失敗した場合も同じ。
   - `hmd run` の終了処理は `hmd off` と同じで、`--with-driver` の指定がなくても既存の登録を解除することがある。この終了処理では、設定やプレイエリアの復元などが先に失敗すると、登録解除を試みる前に処理が止まる。
4. 確認前に ASTAROT を停止し、`app start --settings-dir DIR --require-isolation` で起動する。入力を送る前に ASTAROT が `DIR` を使っていることを確認する。検証済みの対象は ASTAROT のみ。通常の起動で `--settings-dir` を省くと、普段の設定が使われることがある。[宣言と制限](profiles.ja.md)を確認する。
5. モデルの取得とマイクの使用は、アプリ自身の画面で本人の同意を得てから行う。
6. 記録には使った PC、時刻（UTC との差を含む）、各ソフトの版を書く。ある PC での結果を、一般の保証として扱わない。

## 必要なもの

- SteamVR が入った Windows 10、11 か Linux（x86-64）（CI は単体テストを Windows と Linux で動かす）
- クライアントの道具には Python 3.11 以降と [pyopenvr](https://github.com/cmbruns/pyopenvr)
- `sergulath audio` には、Windows では PyAudioWPatch（`pip install .[audio]`）と、読み上げの確認に仮想のオーディオケーブル（VB-CABLE で確かめた）。Linux では `pactl` と `parec`（libpulse）と、PulseAudio か PipeWire
- Linux でアプリのボタンを押すには、システムの Python で使える AT-SPI の Python バインディング（python-gobject と at-spi2-core。Debian では python3-gi と gir1.2-atspi-2.0）。ウィンドウの撮影には X のディスプレイ（Wayland のデスクトップでは XWayland）と libX11
- 仮想コントローラーのドライバーには Rust のツールチェーン（C++ のコンパイラーは要らない。ドライバーが自分で vtable を作る）。CI は Windows と Linux でビルド、試験、配置をする。SteamVR で試したのは Windows だけ

### Linux

Linux でも `pip install .` でインストールでき、すべてのコマンドが動きます。部分ごとに使うものは次のとおりです。

| 部分 | Windows | Linux |
|---|---|---|
| プロセスと Steam | `tasklist`、`taskkill`、レジストリ | `/proc` とシグナル。Steam は `~/.steam/steam`、`~/.local/share/Steam`、Flatpak のフォルダーの順に探し、`PATH` にある `steam` で起動する。SteamVR は vrmonitor に SIGTERM を送って終わらせる |
| SteamVR の起動 | Steam を通す | Steam を通す。Steam が動いていて、サインインしている必要がある。Linux の SteamVR は Steam Linux Runtime（sniper）の中で動き、compositor を Steam の launcher service を通して起動するため。中のプロセス名もホストと同じように読める（`vrmonitor.exe`。`core/host.py` を参照） |
| アプリのボタンを押す（`app press`、`type`、`home`、`caption sample`） | UI Automation（Windows PowerShell） | AT-SPI。システムの Python の `gi` を使う（別の Python は `SERGULATH_ATSPI_PYTHON` で指定）。アプリは `NO_AT_BRIDGE=1` なしで動かす必要があり、`app start` はこの変数を外す。WebKitGTK は `<details>` の `<summary>` に役割を付けないので、WebView2 のボタンと同じように押す |
| ウィンドウの撮影（`view open`、`close`、`save`、`caption check --view`） | PrintWindow | Xlib（`libX11` の `XGetImage`）。VR表示（SteamVR の Qt は xcb しか持たない）とヌルドライバーの窓（vrcompositor-launcher.sh が `SDL_VIDEODRIVER=x11` を設定する）は X11 の窓で、Wayland のデスクトップでは XWayland を通る。`DISPLAY` がなければ使えないと表示する |
| `audio` | WASAPI ループバック（PyAudioWPatch） | `pactl` で一覧を取り、`parec` で録る（PulseAudio、または pipewire-pulse を入れた PipeWire）。再生デバイスはシンクで、そのモニターから読む。ASTAROT の仮想マイクの経路もシンク（0.6.x からの「VRCT Managed TTS Input」、`vrct.managed.tts`） |
| 仮想コントローラーのドライバー | `bin/win64/driver_sergulath.dll` | `bin/linux64/driver_sergulath.so`（x86-64）または `bin/linuxarm64/driver_sergulath.so`（ARM64）。SteamVR を動かす PC でビルドする（ランタイムはホストの C ライブラリーのほうが新しければそれを使う）。チェックアウトはホームフォルダーの下に置く（ランタイムはホームフォルダーを共有する） |
| アプリのプロファイル | `%LOCALAPPDATA%\ASTAROT` | `[app.linux]`：deb と rpm のインストール先 `/opt/astarot/astarot`、ログは `$XDG_CONFIG_HOME/astarot/logs`。AppImage や展開した tar.gz は `--exe` か `SERGULATH_APP_EXE` で指定する。確認用の設定フォルダーには Linux のデータフォルダー（`ASTAROT_DATA_DIR`）も入れる |
| `upgrade check` | setup.exe か ZIP。HKCU のスナップショット | リリースの tar.gz を古い版の上に展開する（`[upgrade.linux]`）。版は build-manifest.json から読み、メイン画面は AT-SPI で探す |

Windows でも Linux でもないシステムでは、これらの部分は使えないことを表示して終了コード 1 で終わります（JSON では `"status": "unsupported"` と `unsupported_on`。`suite` は失敗ではなく未対応として数えます）。

2026-11-29 に試した範囲（CachyOS、Wayland の KDE Plasma 6.8.3、SteamVR 2.19.1 beta、Python 3.14.10）：単体テスト（Python 3.11.18 でも）。ドライバーのビルドと配置（`HmdDriverFactory` を公開している）と、`vrpathreg` での登録（`openvrpaths.vrpath` のほかの項目は変わらなかった）。`steamvr status` がランタイムの中の vrmonitor とログの版を読めること、vrmonitor に SIGTERM を送ると SteamVR のプロセスが終わること。PipeWire での `audio devices` と `audio check`（一時的なヌルシンクに 2 秒の音を流して、2020 ms の音を検出）。ASTAROT 0.7.0-beta.2 の Linux 版での、AT-SPI を通した `app start`、`stop`、`status`、`app press`、`caption sample start`、`stop`、`app home`。tar.gz での `upgrade check`。XWayland での Xlib によるウィンドウの一覧と撮影。試していないもの：SteamVR を動かして行うことすべて。その PC の Steam はサインインしておらず、単独で起動した SteamVR（`bin/vrstartup.sh`）は、Steam なしでは compositor を起動できずに止まった。そのため、OpenVR のコマンド（`watch`、`overlay`、`view screenshot`、`chaperone`、`hmd`）、vrserver に読み込ませたドライバーと `controller`、`overlay press`、SteamVR 自身のウィンドウの撮影は、Linux ではまだ測っていない。

2026-12-01 に、Steam を起動してサインインした状態で試した範囲（同じ PC、SteamVR 2.19.6、Wayland の KDE Plasma 6.8.3、NVIDIA GeForce RTX 4080 SUPER とドライバー 620.73.04、Python 3.14.10）：この PC にはヘッドセットをつないでおらず、SteamVR だけでは起動の途中で止まる（`vrstartup.txt`：`VR_Init error, exiting: Hmd Not Found (108)`）。そのため、SteamVR を動かす確認には仮想のヘッドセットを使った。`sergulath hmd on` は写しを取ってから `steamvr.forcedDriver` と `driver_null.*` を設定し、null のヘッドセットのプレイエリアを足した。vrserver は null ドライバーをヘッドセットとして読み込んだ（`vrserver.txt`：`Active HMD set to null.Null Serial Number`、`Found universe 2 in chaperone file`）。しかし vrcompositor は起動せず（試すたびに同じエラー）、`hmd on` は `SteamVR did not start within 90 s (2 attempts)` で失敗した。vrcompositor-launcher.sh は `SDL_VIDEODRIVER=x11` を設定しているが、vrcompositor のログ（`vrcompositor.txt`）には `CHmdWindowSDL: Using Wayland`、`Tried to find direct display through Wayland: (nil)`、`CHmdWindowSDL: VR requires direct mode.`、`Failed to start compositor: VRInitError_Compositor_CannotDRMLeaseDisplay` が出ていた。`hmd off` は設定と `chaperone_info.vrchap` を `hmd on` の前の状態に戻した（設定はキーと値が同じ、プレイエリアのファイルは中身が同じ）。そのあとの SteamVR の再起動は Hmd Not Found (108) で止まって終了コード 4 で終わり、続く `steamvr stop` で SteamVR は終わって、プロセスは残らなかった。そのため、compositor が動いている必要があるものは、Linux ではまだどれも測っていない：`watch`、`overlay`（一覧と `--save`）、`view save` と `view screenshot`、`chaperone show`、`apply`、`restore`、vrserver に読み込ませたドライバーと `controller`、`overlay press`、SteamVR 自身のウィンドウ（状態ウィンドウ、VR表示、仮想のヘッドセットのウィンドウ）の撮影。

## ドキュメント

- [アプリのプロファイルを書く](profiles.ja.md) · [TOML のひな形](../examples/myapp-profile.toml)
- [Steam Frame の SSH 設定](frame-setup.ja.md) · [トラブルシューティング](troubleshooting.ja.md)
- [撮影方法を選ぶ](#pc-から見えるもの) · [ヘッドセットの映像を読む](checks/headset-view.md)
- [ASTAROT の E2E テストを実行する](checks/e2e-suite.md) · [終了処理と復元の注意点](#守ること)
- [環境変数](#環境変数) · [リリースノート](../CHANGELOG.md)

## 作る理由

VR の中でオーバーレイを確かめるには、ヘッドセットをかぶる人が要ります。机に置いた Steam Frame は位置を見失い、数分で待機に入り、コントローラーもいっしょに切れ、VR表示（ミラー）も一色（黒か灰色）になります。SERGULATH はこうした確認を毎回同じ手順で行え、できるところは人がいなくても行えるようにする手順をまとめます。アプリごとのリポジトリに、その場かぎりのスクリプトとして散らばらないようにするためです。

最初に対象にするアプリは [ASTAROT](https://github.com/kein5/astarot) です。アプリに固有の情報（オーバーレイのキー、ログの場所、探すログの行）はプロファイルに分けます。設定分離と upgrade は ASTAROT 向けです。ほかの OpenVR のオーバーレイのアプリにも使えます。自分のアプリ用のプロファイルは [docs/profiles.ja.md](profiles.ja.md) と雛形 [examples/myapp-profile.toml](../examples/myapp-profile.toml) を見て書き、`--profile` にファイルのパスを渡します。

**Sergulath's Emulation, Recording, Gauging & Unattended-Launch Automation Testing Harness**

## 変更の入れ方

ブランチの運用は ASTAROT と同じです。作業用のブランチで変更し、`develop`（既定のブランチ）へのプルリクエストにして、マージコミットでマージします。`main` はリリースのときだけ `develop` から更新します。コミットメッセージは Conventional Commits に従います。

開発環境と確認の回し方（単体テストに SteamVR やヘッドセットは要りません）：

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .                                   # 確認対象のパッケージ
python -m unittest discover -s tests -t .       # Python の単体テスト
cargo test --manifest-path driver/Cargo.toml    # 仮想コントローラードライバー（Rust）
```

変更にあたって守ることは [CONTRIBUTING.md](../CONTRIBUTING.md) を参照してください。

## ライセンス

MIT です（[LICENSE](../LICENSE)）。pyopenvr と OpenVR SDK はそれぞれのライセンス（BSD-3-Clause）のままです（[NOTICE.md](../NOTICE.md)）。

名前は ASTAROT の内部のコードネームと同じく、アスタロトに仕えるとされる悪魔から取りました（[kein5/astarot#689](https://github.com/kein5/astarot/issues/689)）。Sergulath は『真正奥義書（Grimorium Verum）』でネビロスの配下に挙げられています。名前はただの呼び名で、超自然的な意味はありません。
