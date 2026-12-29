<h1 align="center">
  <a name="sergulath"></a>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/logo-horizontal-dark.png">
    <img src="brand/logo-horizontal-light.png" width="600" alt="SERGULATH">
  </picture>
</h1>

<p align="center"><strong>実機や仮想ヘッドセットでSteamVRのオーバーレイを撮影し、コマンドラインから検証できます。</strong></p>

<p align="center"><strong><a href="#クイックスタート">クイックスタート</a></strong> &nbsp; · &nbsp; <a href="#特長">特長</a> &nbsp; · &nbsp; <a href="#コマンド一覧">コマンド一覧</a> &nbsp; · &nbsp; <a href="#ドキュメント">ドキュメント</a> &nbsp; · &nbsp; <a href="../README.md">English</a></p>

<p align="center"><a href="https://github.com/kein5/sergulath/actions/workflows/tests.yml?query=branch%3Adevelop"><img src="images/ci.svg" alt="CI · Tests on develop"></a> <a href="../LICENSE"><img src="images/license.svg" alt="License · MIT"></a> <a href="https://github.com/kein5/sergulath/releases/tag/v0.2.0"><img src="images/release.svg" alt="Release · v0.2.0"></a> <a href="#linux"><img src="images/platform.svg" alt="CLI · Windows and Linux"></a></p>

| 仮想ヘッドセットの両眼映像 | 字幕単体の画素 · ASTAROT1 |
|:---:|:---:|
| ![頭の前と左コントローラーに表示されたASTAROTの字幕](images/captures/headset-view-virtual-hmd-astarot-captions.png) | ![背景のシーンを含まないASTAROTの複数行字幕](images/captures/overlay-save-astarot1-multiline-caption.png) |
| [両眼映像を撮る](#撮影例) | [オーバーレイの画素を保存する](#セッションを記録する) |

頭の前には1行の字幕が、左コントローラーには複数行の字幕が出ています。2026年12月1日にWindows 11とSteamVR 2.19.6を使い、誰もヘッドセットを装着せずに両眼映像を撮影しました。

## 特長

| できること | 手順 |
|---|---|
| オーバーレイの表示状態や透明度、位置を調べます。画素を直接保存したり、片目の映像から切り出したりできます。 | [撮影例](#撮影例) |
| 左右の仮想コントローラーの位置を決めて、手首のランチャーを同じ動きで繰り返し押せます。 | [オーバーレイを押す](#オーバーレイを押す) |
| 追跡状態とオーバーレイの変化をJSON Linesで記録し、追跡が途切れた区間をオフラインで調べます。 | [集計結果を読む](#記録の集計結果を読む) |
| 音声認識と読み上げの代替サーバーから字幕やテスト音を送ってE2Eテストを実行できます。モデルのダウンロードは不要です。 | [装着せずに検証する](#人がかぶらない確認) |

現在は**開発段階 2** です。試作中の機能は[コマンド一覧](#コマンド一覧)に明記しています。最初に検証した実機は Steam Frame です。Linux での SteamVR の動作確認範囲は [Linux](#linux) を参照してください。

## 実測ハイライト

| 結果 | 確認したこと | 検証記録 |
|---|---|---|
| **12/12 回** | 仮想ヘッドセットで 2 回に分けて ASTAROT のログボタンを押し、毎回パネルの表示が切り替わりました。 | [ランチャー · 11/23](checks/measurements-2026-11-23.md#launcher-presses) |
| **480×42 px** | 1920 × 1080 のウィンドウで、左目の映像に 1 行字幕全体が収まりました。 | [両眼映像 · 11/23](checks/headset-view.md#measured-2026-11-23-this-windows-pc-steamvr-2194-astarot-060-beta2-with-its-own-settings) |
| **0.9.0 で 6/6 回** | ASTAROT 0.9.0 で手首の `log` ボタンを再採寸し、仮想ヘッドセットの防御付き検証で 6 回連続の開閉に合格しました。無装着の実機 Frame をソフトウェアで起こしたまま 3 条件を 930 秒ずつ録画し（S1）、3 秒以上の欠落や凍結はありませんでした。11 月 27 日に 26 件中 21 件が成功したのは 0.7.0-beta.3 です。 | [0.9.0](checks/astarot-090.md) · [0.7.0-beta.3](checks/e2e-suite.md#the-settings-window-2026-11-27) |

いずれも 2026 年に Windows で個別に検証した結果です。字幕の寸法は冒頭の画像を撮影する前の検証で測りました。

## クイックスタート

WindowsまたはLinuxでPython 3.13、3.14、3.15のいずれかを使います。SteamVRやヘッドセットがなくてもASTAROTのテスト手順を確認できます。

### ソースからインストールする

この例では既定のブランチ `develop` を使います。最新のリリースを使う場合は `pip install .` の前に `git checkout v0.2.0` を実行してください。[v0.2.0](https://github.com/kein5/sergulath/releases/tag/v0.2.0)（2026年12月24日）のアーカイブからもインストールできます。配布しているのはソースだけです。PyPIのパッケージはまだありません。

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .
```

Windowsで音声も記録する場合は最後の行を `pip install ".[audio]"` に替えてPyAudioWPatchをインストールします。Linuxでは[システムのツール](#linux)を使います。

### オフラインでテスト手順を確認する

プロファイルの一覧を表示してから、手首のランチャーでASTAROTのVRパネルを開閉するケースE16の手順を確認します。

```sh
sergulath profiles
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
```

準備と終了処理の間に `planned     virtual    E16` と表示されます。ここでは手順を表示するだけで、テストは実行しません。

> **実行時の注意**　E16を実行するとASTAROTが再起動し、SteamVRが仮想ヘッドセットに切り替わります。事前に[必要なもの](#必要なもの)と[守ること](#守ること)を確認し、`sergulath driver build` で仮想コントローラーのドライバーをビルドしてください。Linuxでの検証範囲は[Linux](#linux)にまとめています。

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

### 撮影例

[仮想ヘッドセット](#人がかぶらない確認)にASTAROTの字幕が出ているときに、両眼映像を保存したり、片目の映像から1行字幕を切り出したりできます。冒頭の複数行字幕のように画素を直接保存すると、出力先に `ASTAROT1.png` ができます。

```sh
sergulath view save --headset --out records/headset.png
sergulath view save --headset --overlay ASTAROT0 --out records/caption-one.png
sergulath overlay --profile astarot --save records/overlays
```

[撮影方法を比較する](#pc-から見えるもの) · [両眼映像の測定記録](checks/headset-view.md)

### 記録の集計結果を読む

`overlay` で一覧を取得するだけなら読み取り専用です。`overlay press` はコントローラーの入力を送ることがあります。`watch`、`profiles`、`caption check` は読み取り専用です。`caption sample` はアプリ自身のサンプルボタンを押します。計測時の `watch` と `overlay` はバックグラウンドの OpenVR クライアントとして起動済みの SteamVR に接続します。

`watch summary` が読むのは保存済みの JSON Lines ファイルだけです。UTF-8 と BOM 付き UTF-16 に対応しているので Windows PowerShell 5.1 でリダイレクトした記録も読めます。CSV には Frame とオーバーレイの追加行が入りません。機器が 1 台もない回は `time` と `sample` だけの行になります。

時刻が前後していても、標本番号の順に HMD の記録を並べてから区間を判定します。HMD の `pose_valid=false` が続く区間ごとに最初と最後の標本番号と時刻を表示します。集計範囲は 0 からすべての出力元を含めた記録上の最大の標本番号までです。HMD 行がない番号は欠測と数え、そこで区間を切ります。`watch` を途中で止めたときなど、計測しなかった回には行がないので、その数は集計に入りません。

同じ回の時刻は出力元を問わず共通です。同じ標本番号に異なる時刻があれば、ヘッドセットとオーバーレイのどちらの集計でも行番号を示して終了コード 2 を返します。旧形式の空の時刻はこの比較から除きます。

同じ標本番号の HMD 行が複数あるときは、`time`、`pose_valid`、`activity` がすべて一致すれば 1 回と数えます。どれかが違えば、食い違う行の番号を示して終了コード 2 で終わります。

SteamVR にヘッドセットもコントローラーもない回も、`watch` は番号と時刻を持つ `no_devices` 行を残し、集計では欠測と数えます。以前の記録にはこの行がありません。そのような回の Frame とオーバーレイの行は番号 0 と空の時刻なので、複数の回が同じ番号にまとまります。

スタンバイと Frame の取得失敗（SSH、初期化、インターフェース取得のエラーと、途中で止まった読み取り）は標本番号ごとにそれぞれ 1 回まで数えます。個別のオーバーレイが見つからなくても取得失敗には含めません。同時に起きた事象の因果関係は推定しません。

`--format json` では区間ごとに `invalid_pose` を 1 行ずつ出力します。終了コードが 1 の場合も、最後に `summary` を 1 行出力します。既定では終了コードが 1 なら `hmd_samples` は 0 ですが、`missing_hmd` や `frame_errors` が 1 以上になることがあります。既定の終了コードは 0 が集計完了、1 が HMD 標本なし、2 が不正形式（途中で切れた JSON 行を含む）、4 がファイル障害です。

`watch summary --input FILE` に `--require-all-poses-valid` を付けると、標本番号 0 から最後までヘッドセットの位置と姿勢が毎回有効だったかを確認できます。無効な標本や欠測がある場合と空の記録では、同じ集計結果を出力して終了コード 1 を返します。`--overlay-key` とは併用できません。

Windows で SteamVR と TRIMASEL を起動します。`records` フォルダーがなければ作成してください。`>` は既存のファイルを上書きするので、両方のコマンドに同じ未使用のファイル名を指定します。

最初のコマンドでキーボードを 1 秒間隔で 3 回観測します。次のコマンドでその記録をオフラインで集計します。別のアプリを調べる場合はプロファイルを替え、両方のコマンドで同じキーを指定します。

```sh
sergulath watch --profile trimasel --overlay trimasel.keyboard --count 3 --interval 1 --format json > records/keyboard.jsonl
sergulath watch summary --input records/keyboard.jsonl --overlay-key trimasel.keyboard --format json
```

出力は `overlay_summary` の 1 行です。`samples` は指定したキーの標本番号を重複なく数えた値です。内訳は表示中の `visible`、登録済みで非表示の `hidden`、見つからなかった `not_found` です。表示の判定には OpenVR の表示フラグだけを使います。

`missing` は 0 から記録全体の最大番号までのうち、このキーの行がない回数です。Frame の行は OpenVR の観測に含めません。同じ番号の行は時刻と登録状態と表示状態が一致する必要があります。検索エラーも `not_found` に含みます。観測が 1 件以上あれば終了コードは 0 です。観測がなければ 1 を返します。HMD の行は不要です。

キーボードが 1 回表示され、2 回非表示だった場合の出力例です。表示されたかどうかは `visible` で確認します。終了コード 0 だけでは判断できません。

```json
{"source":"overlay_summary","key":"trimasel.keyboard","samples":3,"visible":1,"hidden":2,"not_found":0,"missing":0}
```

表示を自動判定するには集計コマンドに `--require-visible` を付けます。指定したキーの表示フラグが一度も立たなければ、集計結果を出力して終了コード 1 を返します。画像の内容は検査しません。

```sh
sergulath watch summary --input records/keyboard.jsonl --overlay-key trimasel.keyboard --require-visible --format json
```

`--overlay-key` と `--require-found` を併用すると、対象が一度でも見つかったかを確認できます。表示中でも非表示でも成功です。検索がすべて失敗した場合や対象の記録がない場合は終了コード 1 を返します。JSON の項目は変わりません。

表示状態を問わず毎回見つかったかを調べるには `--require-all found` を使います。`--require-final found` は最後の標本だけを調べ、実際の状態を `final_state` に記録します。

非表示を確認するには `--require-hidden` を使います。対象が見つかり、非表示だった標本が一つもなければ終了コードは 1 です。欠測や検索失敗は非表示に数えません。

全標本を調べるには `--require-all visible` または `--require-all hidden` を使います。標本番号 0 から最後まで、毎回対象が見つかって指定の状態なら成功です。空の記録や欠測、検索失敗がある場合や、状態が一度でも違う場合は終了コード 1 を返します。標本と標本の間の変化は検出できません。

最後の状態を調べるには `--require-final visible` または `--require-final hidden` を使います。行の順序にかかわらず、記録全体で番号が最大の標本を調べて `final_state` を出力します。指定と違う状態や検索失敗（`not_found`）、対象の行がない場合（`missing`）は終了コード 1 を返します。

`--require-all not-found` は標本番号 0 から最後まで毎回検索に失敗した場合に成功します。空の記録や標本の抜けがある場合は終了コード 1 を返します。非表示でも一度見つかれば終了コード 1 です。

`--require-final not-found` は最後の標本に検索失敗の記録（`final_state=not_found`）があれば成功します。対象の行がない場合や空の記録では終了コード 1 を返します。検索失敗だけではアプリが終了したかどうかは分かりません。

変化を調べる場合は `--require-visible` の代わりに `--require-transition visible` または `--require-transition hidden` を使います。集計には `became_visible` と `became_hidden` が加わります。標本番号が連続し、両方でキーが見つかった場合だけ変化を数えます。最初から表示中なら、それだけでは表示への切り替わりに数えません。指定した変化がなければ終了コードは 1 です。変化の原因までは特定できません。

```sh
sergulath watch summary --input records/keyboard.jsonl --overlay-key trimasel.keyboard --require-transition visible --format json
```

記録には部屋やデスクトップ、ファイルの名前が写ることがあります。`records/` は git の管理から外しています。

### 人が PC の前にいなくても字幕を確かめる

アプリと SteamVR が動いていれば、アプリがトレイにあっても手動で画面を開く必要はありません。この場合は `caption sample start` が `SERGULATH_APP_EXE` で指定した実行ファイルを起動してメイン画面を開きます。インストールの有無にかかわらず確認対象のアプリの実行ファイルを指定します。プロファイルのインストール先には別のビルドがあるかもしれません。そのため変数が未設定なら何も起動せずに終了コード 2 を返します。

```sh
sergulath caption sample start              # メイン画面を出し、字幕の設定のページを開き、アプリのサンプルを始める
sergulath caption check --view records/caption.png   # 一行の字幕のオーバーレイが表示され、描かれていれば終了コード0
sergulath caption sample start --line multi # 複数行の字幕で同じことをする（左手に付く）
sergulath caption check --line multi
sergulath caption sample stop               # サンプルを止め、設定のウィンドウを閉じる
```

アプリの実行ファイルをもう一度起動すると、実行中のアプリが処理を引き継いでメイン画面を開きます。アプリは1つのままです。

次に Windows の UI Automation（Linux では AT-SPI）を使ってアクセシビリティ上の名前でボタンを押します。名前は UI の言語ごとにプロファイルに記載されています（ASTAROT は `[ui.ja]`）。まずメイン画面で名前を探します。見つからなければアプリのほかのウィンドウ（`[app.other_windows]`）も探します。

ASTAROT 0.7.0-beta.3 以降では「ASTAROTの設定」という別のウィンドウで設定が開きます。`caption sample stop` と `app home` は「設定を閉じる」ボタンでこのウィンドウを閉じます。

サンプルはアプリ自身の機能です。設定のページを開いている間は1秒ごとに字幕を送ります。設定は変えません。`caption check` は字幕のオーバーレイが表示中か、不透明度が 0 を超えて 1 以下か、実際に描かれているかを確認します。不透明度が範囲外（負の値や 1 を超える値）か NaN の場合、`caption check` と `overlay` と `watch --overlay` は JSON に `null`、テキストに `invalid` を出力します。最後の行を送ってから数秒で字幕は消えます。

VR表示に字幕が映るのはヘッドセットの位置が取れている間だけです。机に置いた Steam Frame が位置を見失うと VR表示が一色になります。`--view` はこの映像を空の画像として記録します。`--view` を使うには VR表示のウィンドウを開いておく必要があります（`sergulath view open`）。ウィンドウが閉じているか最小化されていると画像は保存されず、`caption check` は終了コード 4 を返します。誰もかぶらずに字幕を見るには仮想のヘッドセットの映像から切り出します（[人がかぶらない確認](#人がかぶらない確認)）。

## コマンドラインを中心にする

SERGULATH の機能はすべて `sergulath` のサブコマンドとして提供します。コマンドは手で入力してもスクリプトや CI、ほかのエージェントから呼び出しても使えます。コマンドどうしはパイプとファイルでつなげます。内部の Python パッケージ（`sergulath.core`）はコマンドから呼び出すための部品です。何も表示せず、単独での利用は想定していません。

どのコマンドも次の決まりを守ります。

- データは標準出力に、メッセージは標準エラー出力に出します。
- 既定の `--format text` は人が読むための形式です。`--format json` では JSON Lines（1行に1件のオブジェクト）で出力するので `jq` やほかのコマンドに渡せます。
- 入力を求めたり待ったりしません。
- 読み取り専用コマンドは SteamVR を起動しません。Steam 経由で SteamVR を起動することがあるのは次の操作です（`steamvr start`、`--restart`、`hmd on/off/run`、`view open/close`、`chaperone restore`）。これらを呼ぶスイートの処理も同様です。
- 結果の保存先は `--csv` や `--save` で指定します。`settings set`、`hmd on`、`view open` は新しい設定を適用する前に写しを `records/settings/` に自動で保存します。`settings restore` は使った写しを復元済みにします。新しい写しは取りません。

| 終了コード | 条件と例外 |
|---|---|
| 基本動作 | 終了コードは `0` が完了、`1` が条件未達または機能を利用できない場合、`2` が使い方の誤り、`3` が SteamVR を利用できない場合、`4` が失敗です。`driver run` と `hmd run` は既定で子コマンドの終了コードを返します。子コマンドを始められないときは何も変えずに `2` を返します。復旧に失敗すると、標準エラーに理由と子の終了値（`child_exit`）を出します。`--` の前に `--strict-restore` を指定した場合だけ、復旧失敗時は `4` を優先します。 |
| `frame overlays` | `frame overlays` は、指定したオーバーレイが 1 つも見つからないか、`--save` で保存できる画像がなければ `1`、ヘッドセット側の OpenVR 初期化失敗（`init_error`）で `3` を返します。`4` を返すのは、インターフェースを取得できないとき（`interface_error`）、一部のオーバーレイを読む前に読み取りが止まったとき（`unread`）、画像を PC へコピーできないとき（`copy_error`）です。 |
| `suite run` | `suite run` はケースの失敗またはエラーで `1` を返します。長いケースを `--slow` なしで選んだときのように1件も実行しなかった場合も `1` です。`--strict-cleanup` を付けた場合はリセットや終了処理の失敗を示す `4` がケース失敗の `1` に優先します。指定がなければ復旧失敗を報告しても終了コードは変わりません。 |

実行でつまずいたときは [docs/troubleshooting.ja.md](troubleshooting.ja.md) を参照してください。

### 環境変数

一部の設定は環境変数でも渡せます。オプションの代わりに使うことも、オプションを省いたときの予備として使うこともできます。

| 変数 | 役割 |
|---|---|
| `SERGULATH_APP_EXE` | プロファイルの `exe` の代わりに使うアプリの実行ファイル（AppImage や展開しただけのビルドなど）。`--exe` の方が優先されます。隠れたメイン画面を出すとき、`caption sample start` はこれだけを起動します（プロファイルの `exe` は起動しない）。 |
| `SERGULATH_ATSPI_PYTHON` | Linux で、アプリのボタンを押すために使う、AT-SPI バインディングを持つ Python。 |
| `SERGULATH_STATE_DIR` | PC ごとのロックとその状態を置くフォルダー（既定はローカルのアプリデータフォルダー）。 |
| `SERGULATH_OWNER` | この作業フォルダーが PC のロックを持つときの名義（既定はフォルダーのパス）。 |
| `SERGULATH_UPGRADE_FROM` / `SERGULATH_UPGRADE_TO` | `sergulath upgrade check` で `--from` / `--to` が無いときに使う、ローカルの配布ファイルのパス。 |
| `SERGULATH_OPENVR_LIB` | Linux でローカル実行する際の OpenVR フォールバック読み込みに使う `libopenvr_api.so` のパス（ヘッドセット側の環境に設定した場合は `frame` プローブもこれを参照。既定 `/opt/steamvr/bin/linuxarm64/libopenvr_api.so`）。 |
| `SERGULATH_FRAME_OPENVR_LIB` | PC 側からヘッドセット上の `libopenvr_api.so` のパスを明示指定する変数。`sergulath frame` が SSH 越しに `SERGULATH_OPENVR_LIB` として転送するため、PC ローカルの `SERGULATH_OPENVR_LIB` と干渉しません。 |

ほかに SERGULATH 自身が補助プロセスに渡す環境変数が3つあります。利用者が設定するものではありません。`SERGULATH_UIA` はボタンを押す補助プロセスへの要求に使います。`SERGULATH_KEYS` / `SERGULATH_SAVE_DIR` は SSH 越しにヘッドセット上で動くプローブに情報を渡すためのものです。

## オーバーレイを押す

`driver/` にある仮想コントローラーのドライバーは Rust で書いた SteamVR のドライバーです。Windows では DLL、Linux では共有ライブラリーとして動きます。

`sergulath driver status` は登録済みなら SteamVR がドライバーを読み込む前でも終了コード 0 を返します。操作前には `sergulath driver status --require-loaded` で応答も確認できます。未登録の場合や状態の問い合わせに応答がない場合は終了コード 1 を返します。どちらも SteamVR を起動しません。

ドライバーは UDP の `connect` 命令を受けると SteamVR に左右のコントローラーを追加します。SERGULATH は 127.0.0.1 の UDP でコントローラーを動かしてボタンを押します。`controller connect` のほかに `overlay press`（`--dry-run` を含む）や `controller dashboard close` もこの命令を送ることがあります。

`sergulath driver` はクローンしたリポジトリのフォルダーで実行してください。ドライバーのソースはそこにあり、ビルドしたドライバーもそこに置かれます。

操作前に `sergulath controller state --require-connected left` で左手の接続を確認できます。両手を確認するには `--require-connected right` も付けます。両手の状態を表示し、指定した手の接続を 1 つでも確認できなければ終了コード 1 を返します。ドライバーが接続済みと報告しても、アプリから有効な姿勢を取得できるとは限りません。

応答に片手の情報がない場合も `--require-connected` は指定した手だけを判定します。指定した手の情報がなければ終了コード 1 を返します。テキストでは情報がない手を `unknown` と表示し、JSON では元の応答を保ちます。オプションを省いた場合は従来どおり両手の情報がそろわなければ終了コード 4 を返します。

`controller button` で押せるのは、接続済みの仮想コントローラーだけです。未接続なら終了コード 4 になります。`--state up` は未接続でも使えます。

手首のオーバーレイを視界に入れるには、SteamVR のキーとオーバーレイが追従する手を指定します。たとえば ASTAROT1 が左手の仮想コントローラーに付いている場合は `sergulath controller pose --hand left --show ASTAROT1` を使います。

- 移動前に `--show` はヘッドセットの姿勢とオーバーレイの追従先を確認します。姿勢が無効な場合や、指定した仮想コントローラーが未接続の場合は手を動かさずに終了コード 4 を返します。追従先が違う場合も同じです。
- 移動命令を送った後にアプリから仮想コントローラーの有効な姿勢を取得できなければ、`--show` も `--position` も終了コード 1 を返します。同じ手に実物のコントローラーが割り当てられていないか確認してください。

`sergulath controller dashboard close` は既定でダッシュボードが閉じた時点で成功します。この時点ではアプリがまだ入力を受け取れないことがあります。続けてボタンを押す場合は `sergulath controller dashboard close --require-input` を実行し、終了コード 0 を確認してください。最初から閉じている場合も含め、3 秒以内にダッシュボードが閉じていてアプリが入力を受け取れることを同時に確認できなければ 1 を返します。

```sh
sergulath driver build --toolchain 1.100.0-x86_64-pc-windows-gnu   # 最初に1回。build/driver/sergulath に置く
# （Linux では `sergulath driver build`。x86-64 は bin/linux64/driver_sergulath.so、ARM64 は bin/linuxarm64/driver_sergulath.so に置く）
sergulath driver register --restart       # SteamVR はドライバーを起動のときに読む。状態の窓から終了し、Steam から起動し直す
sergulath controller connect --hand left
sergulath controller pose --hand left --position -0.2 1.1 -0.4   # ランチャーは左手に付く
sergulath overlay press --overlay ASTAROT3 --button log --dry-run # 狙って、SteamVR 自身の当たり判定を表示する
sergulath overlay press --overlay ASTAROT3 --button log           # トリガーも押す
sergulath driver unregister --restart     # 普段の状態に戻す
# 1つのコマンドのあいだだけ登録する（失敗時も解除を試みる）:
sergulath driver run --restart -- sergulath overlay press --overlay ASTAROT3 --button log
```

ASTAROT などのアプリは `GetControllerState` でボタンの状態を読みます。ドライバーのレガシーの割り当てを通じてアプリに届くのはトリガー（`k_EButton_SteamVR_Trigger`）、グリップ、アプリケーションメニューです。システムボタンは SteamVR 自身が使います。

2026-11-23 に SteamVR 2.19.4 で検証しました。Steam Frame は机の上でスタンバイになっていました。仮想コントローラーのドライバーは Frame のドライバーと一緒に読み込まれました。2つのコントローラーには正しい位置と左右の役割が付きました。ASTAROT のランチャーも仮想の左手に追従しました。

ところが SteamVR の `ComputeOverlayIntersection` はすべてのオーバーレイで当たりなしを返しました。SERGULATH 自身が作った不透明なオーバーレイでも、オーバーレイのアプリとして呼び出しても結果は同じでした。ASTAROT のレーザーも同じ呼び出しを使うため、この状態では何も押せません。VR View も黒くなります。

`ShouldBlockStandbyMode` を制御する `standby block` は内部の UDP 命令で公開 CLI にはありません。ドライバーからスタンバイを止めても結果は変わらず、ヘッドセットはどちらでも `idle` でした。ASTAROT のログ（`overlay grab: hand 2 grip true hit none`）では仮想のグリップが届いていてもレーザーはどこにも当たっていませんでした。残る違いはヘッドセットの位置が取れないことでした。

仮想のヘッドセット（`sergulath hmd`）を使うと、誰もかぶらずにランチャーを押せます（2026-11-23、同じ PC）。

```sh
sergulath hmd run --with-driver -- python examples/astarot_launcher_e2e.py 6
```

`hmd run` は `steamvr.forcedDriver` と `driver_null.*` の写しを取ってから設定を変えます。`--with-driver` を指定したときだけ仮想コントローラーを登録し、Steam から SteamVR を起動し直します。null のヘッドセットが返す頭の位置は立ち位置の原点に固定されています。

ゲームが動いていないと SteamVR はダッシュボードを開きます。開いている間はアプリにボタン入力が届かないので、スクリプトはダッシュボードを閉じてアプリが入力を受け取れることを確認します。次にランチャーが頭のほうを向くように左手を置いてログのボタンを6回押します。2回の実行で12回とも VR パネルが開閉しました。手で試した10回もすべて開閉しました。

終了時に `hmd run` は設定を戻して今回追加した登録を外し、SteamVR を起動し直します。Steam Frame は自動でヘッドセットに戻りました。仮想のヘッドセットを使っている間は Frame が SteamVR のヘッドセットから外れるため、PC からの映像は映りません。

トリガーは 0.3 秒押し続けます。ASTAROT は 0.15 秒の押下を取りこぼしました。0.6 秒では長押しになり、ログのボタンならログを呼び戻します。

## 人がかぶらない確認

机に置いた Steam Frame は位置を見失って待機に入り、コントローラーも切れます。人がいないときは仮想のヘッドセットとコントローラーを使います。モデルが必要な検証には代替サーバーを使います。

| 確かめること | 方法 | 詳しく |
|---|---|---|
| 頭の位置が決まったヘッドセット | `sergulath hmd on --with-driver --window 0 0 1920 1080`（写しを取り、Steam から起動し直す）、`hmd off` | [オーバーレイを押す](#オーバーレイを押す) |
| ヘッドセットに映るもの | `sergulath view save --headset --out records/headset.png`：仮想のヘッドセットのウィンドウ。両目、シーンとオーバーレイ | [PC から見えるもの](#pc-から見えるもの) |
| かぶった人に見えるとおりのオーバーレイ1つ | `sergulath view save --headset --overlay ASTAROT0 --out records/caption-one.png`：オーバーレイの位置と較正用の目印から範囲を求めて切り出す。SteamVR が画素を渡さないオーバーレイ（GPU のテクスチャ、待機中のヘッドセット）も読める | [docs/checks/headset-view.md](checks/headset-view.md) |
| 話者名つきの字幕（モデルなし） | `sergulath asr serve`：決めた文を話者のラベル付きで送る speech.cpp の代わりのサーバー | [docs/checks/speaker-names.md](checks/speaker-names.md) |
| 読み上げが仮想マイクに届くか（モデルなし） | `sergulath tts serve` が音で答え、`sergulath audio check` が仮想ケーブルのループバックを聞く | [docs/checks/tts-virtual-mic.md](checks/tts-virtual-mic.md) |
| VR表示とプレイエリア | `sergulath view open` / `close`、`sergulath chaperone show` / `apply` / `restore` | [docs/checks/view-and-chaperone.md](checks/view-and-chaperone.md) |
| アプリの E2E のケースを一度に | `sergulath suite run --cases suites/astarot-e2e.toml`（ASTAROT の 26 件。アプリは専用の設定フォルダーで動かす） | [docs/checks/e2e-suite.md](checks/e2e-suite.md) |

E16 の操作順は実行前に `plan` で確認できます。`plan` はケース定義を読み、参照できるプロファイルでランチャーのボタン設定も確認します。同じ指定で `run` を実行すると ASTAROT を停止・再起動し、SteamVR を仮想ヘッドセットに切り替えます。

```sh
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
sergulath suite run  --cases suites/astarot-e2e.toml --only E16
```

VR表示の字幕や待機からの復帰を確認するには、人がヘッドセットをかぶって位置が取れている必要があります。追跡が戻るかを調べるにはヘッドセットを持ち上げます。単体で動くヘッドセット自身が描く画面の確認にも人が必要です。

## TRIMASEL のオーバーレイ登録を確認する

リポジトリのルートで同梱プロファイルのプロセス名とキーを確認し、6 件の実行計画を表示します。ここまでは SteamVR もヘッドセットも不要です。

```sh
sergulath profiles check --profile trimasel --for app-process
sergulath profiles check --profile trimasel --for overlay
sergulath suite plan --cases suites/trimasel-overlays.toml --require-profile
```

実機では検証に使える Windows PC で SteamVR と TRIMASEL が起動している状態から始めます。先に利用権と復旧待ちの有無を調べます。

```sh
sergulath lock status
sergulath lock diagnose
```

どちらも終了コード 0 の場合に進みます。前回のログを残すため、記録先は毎回新しいフォルダーを指定してください。

```sh
sergulath suite run --cases suites/trimasel-overlays.toml --require-profile --record records/trimasel-01 --format json
```

キーボードとランチャーに加え、左右のポインターとレーザーを 1 件ずつ調べます。6 件すべてのキーが登録されていれば非表示でも合格です。入力操作は行わず、アプリも起動したままにします。実際の表示や文字入力は別に確認する必要があります。

## SteamVR の電源設定を一時的に変える

この試験では SteamVR の消灯を遅らせたり、待機中も描画を続けたりできるかを調べます。消費電力が増える可能性があります。**消灯した Frame を PC から確実に再点灯させることはできません。** Frame 本体や OS の設定は変更しません。ミラーの更新、追跡の回復、本体の点灯は別々に確認します。

実機を選んで SteamVR を起動します。他の作業を終了して未復元の変更を戻してください。まず通常の状態を記録してから次の二つの変更を一つずつ試します。両方を同時に指定することもできます。

```sh
sergulath sleep status --format json
sergulath sleep run --duration 900 --screen-timeout 1800 --restart --format json
sergulath sleep run --duration 900 --keep-rendering --restart --format json
sergulath sleep wait --timeout 30 --format json
```

- `status` はファイル上の設定値と復元待ちの写しを読み取ります。キーがない場合（`{"__absent__": true}`）は実効既定値が不明です。
- `run` は SteamVR の利用権を占有します。仮想 HMD の使用中は開始しません。SteamVR を停止して指定したキーだけを保存・変更し、Steam 経由で再開します。`--screen-timeout` では `power.turnOffScreensTimeout` を秒単位で指定します。`--keep-rendering` は `power.pauseCompositorOnStandby=false` を設定します。時間には正の有限値を指定してください。`--duration` は再開後に設定を読み戻してからの試験秒数です。試験前後の再起動時間は含みません。終了時や Ctrl+C で中断したときは SteamVR を停止して同じ写しから元の値に戻します。元々なかったキーは削除します。その後 SteamVR を再開して設定を読み戻します。終了コード 0 は試験と復元の完了を示します。
- `wait` は入力を送らずに HMD を観測します。HMD が接続されていて姿勢が有効であることに加え、追跡が `running_ok`、活動が `user_interaction` なら、初回の観測でも終了コード 0 を返します。時間切れは 1 です。本体の点灯は `unknown` のままです。使い方の誤りは 2、必要な SteamVR の未起動は 3、競合・中断・復元失敗は 4 です。

強制終了や復元失敗の後は元の作業フォルダーで `sergulath lock status`、`sergulath sleep status`、`sergulath settings pending` を確認します。`lock status` の `unverified_pids` にある PID は元のプロセスのものかどうか確認できていません。利用権は維持されます。強制解除を検討する前にプロセスと元の作業状況を確認してください。

最初の停止処理で写しを保存する前に強制終了した場合は、まだキーを変更していません。復元待ちがなく SteamVR が停止していれば `sergulath steamvr start` で起動します。

すべてのセッションで現行版の CLI を使います。旧版の `.guard` ファイルが残っていると表示されたら、すべての SERGULATH を終了します。ファイルが使用中でないことを確認してから表示されたファイルだけを削除し、現行版で再試行します。

実行中と確認できたコマンドの利用権は `lock release --force` でも解除できません。現行版は実行中に OS のファイルロックを保持するため、PID が再利用されても終了した処理を識別できます。

実行中の印がない旧形式の利用権では、元のプロセスの終了を確認してからこのコマンドで未確認の PID だけを外せます。復旧用の予約は残ります。外せる PID がなければ終了コード 4 を返します。復元には元の所有者（設定していた場合は同じ `SERGULATH_OWNER`）を使います。

復元待ちの間は利用権によって他の変更ができなくなります。同じフォルダーからの二重復元もできません。試験プロセスが終了したことを確認してください。標準エラーに出た **その試験の写しのパス** を指定して `sergulath settings restore --snapshot "FILE" --restart` を実行し、再度状態を確認します。起動に90秒以上かかる場合は復元コマンドに `--timeout 240` を追加すると1回の起動を4分まで待てます。

写しは元の場所に残してください。復旧時には所有者、写しと設定ファイルのパス、対象キーを確認します。開発初期の写しには所有者情報がありません。予約も失われている場合に使うのは元の records/settings フォルダーにある出所の確かな原本だけです。`--snapshot` で正確なパスを指定して `--restart` を付けます。

書き戻し直後に SteamVR が起動済みと表示されたら同じ復元コマンドを再試行します。再開と読み戻しに成功するまで復元待ちが残ります。仮想 HMD の試験は先に `hmd off` で終了してください。復元保護は解除しません。

JSON Lines にはホストと UTC 差付き時刻を記録します。OS と SERGULATH の版に加えて、取得できた場合は SteamVR の版も残します。対象 HMD、変更前後の値、復元結果も記録します。Frame とアプリの版は別に記録します。

`watch` と動きのある画面の録画を併用して映像の最終更新時刻を照合します。入力を試す場合は手の識別、`hit_uv`、アプリ側の結果も別途記録します。これらのコマンドは押下操作や本体内の映像確認を行いません。

## コマンド一覧

`sergulath --help` でコマンドの一覧を表示できます。各コマンドのオプションは `sergulath overlay --help` などで確認してください。段階の列は[開発計画](#計画)に対応しています。

[追跡とログ](#追跡とログ) · [撮影と字幕](#撮影と字幕) · [SteamVRと設定](#steamvrと設定) · [仮想機器](#仮想機器) · [音声認識と読み上げ](#音声認識と読み上げ) · [アプリのテスト](#アプリのテスト)

### 追跡とログ

| コマンド | 機能 | 段階 |
|---|---|---|
| `sergulath watch` | ヘッドセットとコントローラーの接続、位置の有無、追跡の状態、ヘッドセットの活動の状態を一定の間隔で記録する | 0（済み） |
| `sergulath watch summary` | 保存した JSON Lines からヘッドセットの姿勢が無効だった区間か、指定したオーバーレイの表示回数を集計する | 0（済み） |
| `sergulath logs` | `vrserver.txt`、`vrcompositor.txt`（SteamVR が `*.previous.txt` に移した分を含む）、アプリのログから1本の時系列を作る（時刻は UTC との差を付けた現地時刻） | 0（済み） |

### 撮影と字幕

| コマンド | 機能 | 段階 |
|---|---|---|
| `sergulath overlay` | アプリのオーバーレイを一覧にし、画素を保存する（`IVROverlay::GetOverlayImageData`）。`--placement` で付いている先と位置を読み、`watch --overlay` で時間を追って記録する | 0（済み） |
| `sergulath view save` / `screenshot` | ヘッドセットに映っているものを保存する。VR表示のウィンドウ（シーンとオーバーレイ）、仮想のヘッドセットのウィンドウ（`--headset`）、SteamVR のスクリーンショット（シーンだけ）のどれか。`--headset --overlay KEY` は SteamVR が画素を渡さないオーバーレイを、仮想のヘッドセットの映像から切り出す。[PC から見えるもの](#pc-から見えるもの)と [docs/checks/headset-view.md](checks/headset-view.md) を参照 | 0（済み） |
| `sergulath view open` / `close` | 人の手なしで VR表示を開き（`steamvr.showMirrorView` の写しを取って SteamVR を起動し直す）、元に戻す。[docs/checks/view-and-chaperone.md](checks/view-and-chaperone.md) を参照 | 1（済み） |
| `sergulath caption sample start` / `stop`、`sergulath caption check` | アプリのサンプルの字幕をセッションの側から送り、字幕のオーバーレイが描かれているかを確かめる | 0（済み） |
| `sergulath frame overlays` | 単体で動くヘッドセット自身のシステムのオーバーレイを SSH で読む（状態と、読めるものは画像）。設定は [docs/frame-setup.ja.md](frame-setup.ja.md) | 1（試作） |
| `sergulath frame worn status` / `on` / `off` / `run` | 机に置いた Steam Frame を装着中と同じように起こしておく。**ヘッドセット本体の設定を 1 つ変え**、あとで元に戻す。[docs/frame-setup.ja.md](frame-setup.ja.md#ヘッドセットを起こしておくframe-worn) | 試作 |

### SteamVRと設定

| コマンド | 機能 | 段階 |
|---|---|---|
| `sergulath steamvr status` | SteamVR が動いているか、`vrmonitor` が動いているか、版、ヘッドセットとコントローラーの状態を示す | 0（済み） |
| `sergulath steamvr start` / `wait` / `stop` | SteamVR を Steam から起動し、ヘッドセットの接続（または追跡）を待ち、SteamVR を終了する | 0（済み） |
| `sergulath sleep status` / `run` / `wait` | SteamVR の電源設定を一時的に変え、HMD の追跡状態を観測する | 試作 |
| `sergulath settings show` / `set` / `restore` / `pending` | SteamVR の設定（`section.name=値`）。変える前に対象のキーの写しを取り、キーごとに元に戻す。仮想ヘッドセットがすでに有効なときに取った写し（「before」に `forcedDriver` `null` が入っているもの）には印を付け、`--allow-virtual-before` を付けない限り復元しない | 0（済み） |
| `sergulath chaperone show` / `apply` / `restore` | プレイエリアを読む。`chaperone_info.vrchap` の写しを取ってから、chaperone の設定 API で大きさ（と壁）を設定する。`restore` でファイルを書き戻す。SteamVR 2.19.4 は「一時的」な反映もファイルに書くので、変更は今の起動のあいだだけでは終わらず、`restore` まで残る | 1（済み） |
| `sergulath lock status` / `diagnose` / `release --force --lease-id ID` | この PC で SteamVR を使っているのは誰かを表示する。SteamVR を起動・終了・再起動するコマンドと、ヘッドセット、ドライバー、設定を変えるコマンドは、PC ごとに一つの「利用権」を共有する。別の作業フォルダーからの実行は、相手のコマンドが終わるか、相手の変更（`hmd on`、`view open`、`chaperone apply`、`settings set`）が元に戻るまで、終了コード 4 で断る。`diagnose` は、残っている利用権の理由と、元に戻すフォルダーとコマンドを示す。何も変更しない | 2（試作） |

### 仮想機器

| コマンド | 機能 | 段階 |
|---|---|---|
| `sergulath hmd on` / `off` / `run` / `status` | 人がかぶらない確認のための仮想のヘッドセット（SteamVR に同梱の null ドライバー）。変える設定の写しを取り、失敗したときも元に戻す。null のヘッドセットの universe に立位のプレイエリアを足すので、SteamVR はルームセットアップを開かない。このプレイエリアは `hmd off` で取り除く | 2（試作） |
| `sergulath driver build` / `register` / `unregister` / `run` / `status` | 仮想コントローラーのドライバー（左手と右手を出す OpenVR のドライバー）。`driver register` の終了後も登録は残るため、`driver unregister` で解除する。`driver run` は終了時に解除を試みる。[オーバーレイを押す](#オーバーレイを押す)を参照 | 2（試作。前倒し） |
| `sergulath driver worn on` / `off` | この PC の SteamVR にヘッドセットを装着中と伝え、無人の確認中にスタンバイへ入らないようにする。ドライバーの読み込みが必要で、SteamVR を終了すると解除される。[docs/frame-setup.ja.md](frame-setup.ja.md#ヘッドセットを起こしておくframe-worn) | 試作 |
| `sergulath controller connect` / `disconnect` / `state` / `pose` / `button` / `dashboard` | 仮想コントローラーを動かし、ボタンを押す。`pose --show KEY` は、手首のオーバーレイがヘッドセットの正面に来るように手を置く。`dashboard close` は、アプリへのボタンを止める SteamVR のダッシュボードを閉じる | 2（試作） |
| `sergulath overlay press` | オーバーレイの実際の位置と大きさから、仮想コントローラーのレーザーを指定の場所に向けてトリガーを押す | 2（試作） |

### 音声認識と読み上げ

| コマンド | 機能 | 段階 |
|---|---|---|
| `sergulath asr serve` | speech.cpp の代わりのサーバー（モデルの一覧と Realtime の WebSocket）。決めた文を話者のラベル付きで送り、モデルも音もなしにアプリの字幕の経路を確かめられる。[docs/checks/speaker-names.md](checks/speaker-names.md) を参照 | 2（試作） |
| `sergulath tts serve` | speech.cpp の代わりのサーバー。読み上げの依頼に音（または WAV）で答え、モデルなしでアプリの音声の経路を確かめられる | 2（済み） |
| `sergulath audio devices` / `check` | 音声デバイスを数秒聞き、音量（RMS とピーク、dBFS）としきい値を超えた長さを出す。再生デバイスはループバックで読む（マイクの許可は要らない）。録音デバイスは `--allow-input` のときだけ。[docs/checks/tts-virtual-mic.md](checks/tts-virtual-mic.md) を参照 | 2（済み） |

### アプリのテスト

| コマンド | 機能 | 段階 |
|---|---|---|
| `sergulath profiles` / `check` | 同梱のアプリのプロファイル（アプリと版ごとの情報。まず ASTAROT のもの）を一覧にし、指定したコマンドに必要な項目をオフラインで確認する | 0（済み） |
| `sergulath app status` / `start` / `stop` / `press` / `type` / `home` | 確認するアプリ。専用の設定フォルダーで起動し（`--settings-dir`、`--fresh`）、止め、ボタンを名前で押すほか、文字入力やホーム画面への復帰も行う | 2（済み） |
| `sergulath suite list` / `plan` / `run` | ケース定義ファイル（TOML）から E2E のケースを順に実行し、成功、失敗、エラー、未対応、人手、スキップを数える。ASTAROT の 26 件は `suites/astarot-e2e.toml`。[docs/checks/e2e-suite.md](checks/e2e-suite.md) を参照 | 2（済み） |
| `sergulath soak` | 動いているアプリを一定時間（既定 30 分）見守り、プロセスが落ちないこと、ウォームアップ後のプロセスツリーのメモリ使用量が増え続けないこと、指定したオーバーレイが表示され続けることを確かめる（読み取りだけ）。[docs/checks/soak-and-upgrade.md](checks/soak-and-upgrade.md) を参照 | 2（済み） |
| `sergulath upgrade channel` / `check` / `restore` | **現状は ASTAROT 専用**（NSIS インストーラー、`build-manifest.json`、プロファイルの `[upgrade]` 節など ASTAROT の配布形式を前提にしている）。更新チャネルのマニフェストを確認する（読み取りだけ）、または隔離したフォルダーで旧版（0.6.0）からベータチャネルかローカルの配布ファイルへ更新し、設定とモデルが引き継がれて通常起動できることを確かめる。`restore` は、インストーラーの実行中に強制終了された確認のあとで Windows のレジストリを元に戻す。[docs/checks/soak-and-upgrade.md](checks/soak-and-upgrade.md) を参照 | 2（済み） |

## 計画

段階0では既存のスクリプトをコマンドにしました。段階1では人がいない状態で実機のヘッドセットをどこまで検証できるかを調べました。Steam Frame が待機中だと SteamVR はオーバーレイの当たり判定を返さず、画素も渡しません。位置を見失っている間は VR表示も空です。

この結果をもとに段階2では位置が必要な検証に仮想機器を使い、画素が必要な検証にはヘッドセットの映像を使うことにしました。モデルが必要な検証には代替サーバーを使います。これらの検証を1つにまとめて実行する道具も作りました。

## PC から見えるもの

2026-11-22 に Steam Link でつないだ Steam Frame と SteamVR 2.19.4、VRChat で測定しました。ヘッドセットの前に市松模様の試験用オーバーレイを出して、どの経路に写るかを確かめました。

| 経路 | シーン（アプリの映像） | オーバーレイ（字幕、試験用のオーバーレイ） | ヘッドセット自身の画面（Steam Frame の「プレイエリア外」のカメラの画面） |
|---|---|---|---|
| VR表示のウィンドウ（`sergulath view save --out records/view.png`） | 写る | 写る | 写らない。ヘッドセットがその画面を出している間、VR表示は黒くなった |
| SteamVR のスクリーンショットの API（`sergulath view screenshot --dir records`） | 写る | 写らない | 写らない |
| オーバーレイの画素（`sergulath overlay --save records/overlays`） | 写らない | 1つずつ写る。画素で渡されたオーバーレイだけで、ヘッドセットの待機中は写らない | 写らない |
| 仮想のヘッドセットのウィンドウ（`sergulath view save --headset --out records/headset.png`。1つだけなら `--overlay KEY`。2026-11-23 に測定） | 写る | コンポジターが描いたとおりに写る | 当てはまらない |

単体で動くヘッドセットは本体側でシステムの画面を描きます。この画面は PC のコンポジターを通らないため、PC 側のどの経路にも写りません。

登録した鍵を使って Steam Frame に SSH で接続し、`sergulath frame overlays` で本体側のオーバーレイを調べました。Frame 本体でも SteamVR が動いています。vrserver、vrcompositor、vrdashboard のほかに、追跡とカメラを担う XRService が動きます。vrlink は PC の映像を受け取り、gamescope は Steam の 2D 画面を表示します。

「プレイエリア外」の画面には本体側のオーバーレイが使われています。`system.systemui` には「プレイスペース外でカメラを有効にする」ボタンがあり、`XRService-CameraOverlay` にはカメラの映像が映ります。次の表はヘッドセット上のバックグラウンドのクライアントから見た結果です。

| ヘッドセット上の経路 | 結果 |
|---|---|
| オーバーレイの状態（表示、透明度） | どのシステムのオーバーレイでも読める。その画面が出ているかがわかる |
| オーバーレイの画素（`GetOverlayImageData`） | 画素で渡されたオーバーレイだけ読める。`system.systemui`（ボタンを含む UI の画像の寄せ集め）は読める。カメラの映像、ヘッドセットのビュー、Steam の画面は GPU のテクスチャで、エラー24 になる |
| ヘッドセットに映る合成後の画像 | まだ見つかっていない。コンポジターのデバッグ用のコマンド `screenshot_all_request` は受け付けられたが何も書かなかった。Vulkan の取得用のレイヤーを使うには、設定を変えてコンポジターを起動し直す必要があり、読み取りだけのこの道具ではしない |

VR表示にシーンが映るのはヘッドセットの位置が取れている間だけです。机に置いた Frame が位置を見失うと追跡の状態が `calibrating_out_of_range` になり、ツールバーより下が黒か灰色の一色になります。このとき `view save` は画像が空だと報告して終了コード1を返します。

仮想のヘッドセットを使った検証では SteamVR 2.19.4（2026-11-23）の VR表示は黒いままでした。null ドライバーがミラーを渡さなかったためです。SteamVR 2.19.6（2026-12-01、同じ Windows PC）ではシーンと SteamVR のダッシュボードが映り、`view save` は終了コード0を返しました。`view save --headset` は仮想のヘッドセットを使えばどちらの版でも動作し、null ヘッドセットに届く映像も写ります。

## 守ること

1. 既定では読み取りだけを行う。変更するときは動作を表す語かオプションを明示する。
2. SteamVR の設定やプレイエリアに新しい値を適用する前に写しを取る。`hmd run` は失敗時も終了時に復元を試みる。手動の変更は対になる操作（`hmd off`、`settings restore`、`view close`、`chaperone restore`）まで残る。
3. `driver register` の終了後も仮想コントローラーのドライバーは登録されたままになる。`driver register` には `driver unregister`、`hmd on` には `hmd off` を対にして使う。登録状態は `sergulath driver status` で確認する。
   - `driver run`、`hmd on`、`hmd run` は対象パスが既に登録されていると、SteamVR を停止する前に終了します。HMD の操作で登録を追加するのは `--with-driver` を指定したときだけです。この指定がない `hmd run` の子コマンドは、一時登録に `driver run` を使えます。子が `driver register` で明示的に登録した場合は、別途 `driver unregister` で解除してください。
   - `driver run`、`hmd run`、`hmd off` は、その実行で追加を確認した登録だけを解除します。登録後の再起動に失敗しても、両方の `run` は復旧を試みます。`hmd on` の失敗後は同じ作業フォルダーで `hmd off` を実行してください。
   - 中断時や旧形式などで所有を確認できない場合は自動解除しません。旧版の HMD の写しに対応する登録記録がなく、登録が残っている場合、`hmd off` は設定とプレイエリアを戻し、SteamVR を停止したまま `4` を返します。開始時と同じ OpenVR 登録ファイルを使って復旧してください。子の `driver run` を含め、解除に失敗した場合はドライバーの再読み込みを防ぐため HMD 復旧時に SteamVR を停止したままにします。再度 `hmd off` を実行しても使用済みの記録では解除しません。解除完了を確認できず登録が残っているときは、その旨を通知して `4` で終了します。`driver status` でパスを調べ、自分の登録と確認できた場合だけ手動で解除してください。
4. 確認前に ASTAROT を停止し、`app start --settings-dir DIR --require-isolation` で起動する。入力を送る前に ASTAROT が `DIR` を使っていることを確認する。検証済みの対象は ASTAROT のみ。通常の起動で `--settings-dir` を省くと、普段の設定が使われることがある。[宣言と制限](profiles.ja.md)を確認する。
5. モデルの取得とマイクの使用はアプリ自身の画面で本人の同意を得てから行う。
6. 使った PC、時刻（UTC との差を含む）、各ソフトの版を記録する。ある PC での結果を一般の保証として扱わない。

## 必要なもの

- SteamVR をインストールした Windows 10 または 11、もしくは Linux（x86-64）が必要です。CI では Windows と Linux で単体テストを実行します。
- クライアントの道具には Python 3.13、3.14、3.15のいずれかと [pyopenvr](https://github.com/cmbruns/pyopenvr) が必要です。
- Windows で `sergulath audio` を使うには PyAudioWPatch（`pip install .[audio]`）が必要です。読み上げの確認には仮想のオーディオケーブルも使います（VB-CABLE で検証済み）。Linux では `pactl` と `parec`（libpulse）に加えて PulseAudio か PipeWire が必要です。
- Linux でアプリのボタンを押すにはシステムの Python から AT-SPI の Python バインディングを使えるようにします。必要なパッケージは python-gobject と at-spi2-core（Debian では python3-gi と gir1.2-atspi-2.0）です。ウィンドウの撮影には X のディスプレイ（Wayland のデスクトップでは XWayland）と libX11 が必要です。
- 仮想コントローラーのドライバーには Rust のツールチェーンが必要です。ドライバー自身が vtable を作るので C++ のコンパイラーは不要です。CI では Windows と Linux でビルド、試験、配置を行います。SteamVR で試したのは Windows だけです。

### Linux

Linux でも `pip install .` でインストールできます。すべてのコマンドが動きます。各機能で使うものは次のとおりです。

| 部分 | Windows | Linux |
|---|---|---|
| プロセスと Steam | システムのプロセス一覧（Tool Help）、`taskkill`、レジストリ | `/proc` とシグナル。Steam は `~/.steam/steam`、`~/.local/share/Steam`、Flatpak のフォルダーの順に探し、`PATH` にある `steam` で起動する。SteamVR は vrmonitor に SIGTERM を送って終わらせる |
| SteamVR の起動 | Steam を通す | Steam を通す。Steam が動いていて、サインインしている必要がある。Linux の SteamVR は Steam Linux Runtime（sniper）の中で動き、compositor を Steam の launcher service を通して起動するため。中のプロセス名もホストと同じように読める（`vrmonitor.exe`。`core/host.py` を参照） |
| アプリのボタンを押す（`app press`、`type`、`home`、`caption sample`） | UI Automation（Windows PowerShell） | AT-SPI。システムの Python の `gi` を使う（別の Python は `SERGULATH_ATSPI_PYTHON` で指定）。アプリは `NO_AT_BRIDGE=1` なしで動かす必要があり、`app start` はこの変数を外す。WebKitGTK は `<details>` の `<summary>` に役割を付けない。押せるのは、`<summary>` 自身にクリックの処理があるか `role=button` のときだけ。WebKitGTK の Web ページの入力欄には外から文字を入れる手段がないので、そのようなアプリでは `app type` は失敗する（どちらも WebKitGTK 2.54.5 で測定） |
| ウィンドウの撮影（`view open`、`close`、`save`、`caption check --view`） | PrintWindow | Xlib（`libX11` の `XGetImage`）。VR表示（SteamVR の Qt は xcb しか持たない）とヌルドライバーの窓（vrcompositor-launcher.sh が `SDL_VIDEODRIVER=x11` を設定する）は X11 の窓で、Wayland のデスクトップでは XWayland を通る。`DISPLAY` がなければ使えないと表示する |
| `audio` | WASAPI ループバック（PyAudioWPatch） | `pactl` で一覧を取り、`parec` で録る（PulseAudio、または pipewire-pulse を入れた PipeWire）。再生デバイスはシンクで、そのモニターから読む。ASTAROT の仮想マイクの経路もシンク（0.6.x からの「VRCT Managed TTS Input」、`vrct.managed.tts`） |
| 仮想コントローラーのドライバー | `bin/win64/driver_sergulath.dll` | `bin/linux64/driver_sergulath.so`（x86-64）または `bin/linuxarm64/driver_sergulath.so`（ARM64）。SteamVR を動かす PC でビルドする（ランタイムはホストの C ライブラリーのほうが新しければそれを使う）。チェックアウトはホームフォルダーの下に置く（ランタイムはホームフォルダーを共有する） |
| アプリのプロファイル | `%LOCALAPPDATA%\ASTAROT` | `[app.linux]`：deb と rpm のインストール先 `/opt/astarot/astarot`、ログは `$XDG_CONFIG_HOME/astarot/logs`。AppImage や展開した tar.gz は `--exe` か `SERGULATH_APP_EXE` で指定する。確認用の設定フォルダーには Linux のデータフォルダー（`ASTAROT_DATA_DIR`）も入れる |
| `upgrade check` | setup.exe か ZIP。HKCU のスナップショット | リリースの tar.gz を古い版の上に展開する（`[upgrade.linux]`）。版は build-manifest.json から読み、メイン画面は AT-SPI で探す |

Windows と Linux 以外のシステムでは、これらの機能が使えないことを表示して終了コード 1 を返します。JSON には `"status": "unsupported"` と `unsupported_on` が入ります。`suite` はこの結果を未対応として数えます。失敗には含めません。

2026-11-29 の検証環境は CachyOS、Wayland の KDE Plasma 6.8.3、SteamVR 2.19.1 beta、Python 3.14.10 です。単体テストは Python 3.11.18 でも実行しました。

ドライバーをビルドして配置し、`HmdDriverFactory` を公開していることを確認しました。`vrpathreg` で登録しても `openvrpaths.vrpath` のほかの項目は変わりませんでした。`steamvr status` はランタイム内の vrmonitor とログにある版を読み取れました。vrmonitor に SIGTERM を送ると SteamVR のプロセスが終了しました。

PipeWire では `audio devices` と `audio check` を試しました。一時的なヌルシンクに 2 秒の音を流すと 2020 ms の音を検出しました。

Linux 版の ASTAROT 0.7.0-beta.2 では AT-SPI を通して `app start`、`stop`、`status`、`app press` を試しました。同じ条件で試したコマンドには `caption sample start`、`stop`、`app home` もあります。tar.gz で `upgrade check` も試しました。XWayland では Xlib でウィンドウを一覧表示して撮影しました。

この時点では SteamVR の動作が必要な検証はできませんでした。この PC では Steam にサインインしていませんでした。SteamVR を単独で起動しても（`bin/vrstartup.sh`）Steam なしでは compositor が起動できずに止まりました。そのため Linux では OpenVR のコマンド（`watch`、`overlay`、`view screenshot`、`chaperone`、`hmd`）は未測定でした。vrserver に読み込ませたドライバーと `controller`、`overlay press` も試せませんでした。SteamVR 自身のウィンドウも撮影していません。

2026-12-01 には同じ PC で Steam を起動してサインインした状態で試しました。検証環境は SteamVR 2.19.6、Wayland の KDE Plasma 6.8.3、NVIDIA GeForce RTX 4080 SUPER（ドライバー 620.73.04）、Python 3.14.10 です。

この PC にはヘッドセットをつないでいません。SteamVR だけでは起動の途中で止まりました。`vrstartup.txt` に記録されたエラーは `VR_Init error, exiting: Hmd Not Found (108)` です。そこで仮想のヘッドセットを使いました。`sergulath hmd on` は写しを取ってから `steamvr.forcedDriver` と `driver_null.*` を設定し、null のヘッドセットのプレイエリアを追加しました。vrserver は null ドライバーをヘッドセットとして読み込みました。`vrserver.txt` には `Active HMD set to null.Null Serial Number` と `Found universe 2 in chaperone file` が記録されました。

一方で vrcompositor は何度試しても同じエラーで起動せず、`hmd on` は `SteamVR did not start within 90 s (2 attempts)` で失敗しました。vrcompositor-launcher.sh は `SDL_VIDEODRIVER=x11` を設定しています。それでも `vrcompositor.txt` には `CHmdWindowSDL: Using Wayland` と `Tried to find direct display through Wayland: (nil)` が記録されました。ほかに記録されていたエラーは `CHmdWindowSDL: VR requires direct mode.` と `Failed to start compositor: VRInitError_Compositor_CannotDRMLeaseDisplay` でした。

`hmd off` は設定と `chaperone_info.vrchap` を `hmd on` の前の状態に戻しました。設定はキーと値が一致し、プレイエリアのファイルも中身が一致しました。その後の SteamVR の再起動は Hmd Not Found (108) で止まり、終了コードは 4 でした。続く `steamvr stop` で SteamVR は終了し、プロセスは残りませんでした。

Linux では compositor の動作が必要な検証はまだできていません。未測定のコマンドは `watch`、`overlay`（一覧と `--save`）、`view save`、`view screenshot` です。`chaperone show`、`apply`、`restore` も未測定です。vrserver に読み込ませたドライバーと `controller`、`overlay press` も試せていません。SteamVR 自身のウィンドウ（状態ウィンドウ、VR表示、仮想のヘッドセットのウィンドウ）の撮影も未検証です。

## ドキュメント

- [アプリのプロファイルを書く](profiles.ja.md) · [プロファイルのひな形](../examples/myapp-profile.toml)と[スイートのひな形](../examples/myapp-suite.toml)
- [Steam Frame の SSH 設定](frame-setup.ja.md) · [トラブルシューティング](troubleshooting.ja.md)
- [撮影方法を選ぶ](#pc-から見えるもの) · [ヘッドセットの映像を読む](checks/headset-view.md)
- [ASTAROT の E2E テストを実行する](checks/e2e-suite.md) · [終了処理と復元の注意点](#守ること)
- [環境変数](#環境変数) · [リリースノート](../CHANGELOG.md)

## 作る理由

VR の中でオーバーレイを確かめるにはヘッドセットをかぶる人が必要です。机に置いた Steam Frame は位置を見失い、数分で待機に入ります。コントローラーも切れて VR表示（ミラー）は黒か灰色の一色になります。

SERGULATH では毎回同じ手順で検証できるようにし、可能な範囲で人がいなくても実行できるようにしています。アプリごとのリポジトリにその場かぎりのスクリプトが散らばらないよう、検証手順をまとめています。

最初の対象は [ASTAROT](https://github.com/kein5/astarot) です。オーバーレイのキーやログの場所、探すログの行といったアプリ固有の情報はプロファイルにまとめます。設定分離と upgrade は ASTAROT 向けです。

ほかの OpenVR のオーバーレイアプリにも使えます。[docs/profiles.ja.md](profiles.ja.md) と雛形 [examples/myapp-profile.toml](../examples/myapp-profile.toml) を参考に自分のアプリ用のプロファイルを書き、`--profile` にファイルのパスを渡します。同じ確認を繰り返すときはスイートの雛形 [examples/myapp-suite.toml](../examples/myapp-suite.toml) も使えます。

**Sergulath's Emulation, Recording, Gauging & Unattended-Launch Automation Testing Harness**

## 変更の入れ方

ブランチの運用は ASTAROT と同じです。作業用のブランチで変更して `develop`（既定のブランチ）へのプルリクエストを作ります。マージにはマージコミットを使います。`main` はリリースのときだけ `develop` から更新します。コミットメッセージは Conventional Commits に従います。

次の手順で開発環境を準備してテストを実行できます。単体テストに SteamVR やヘッドセットは不要です。

```sh
git clone https://github.com/kein5/sergulath.git
cd sergulath
pip install .                                   # 確認対象のパッケージ
python -m unittest discover -s tests -t .       # Python の単体テスト
cargo test --manifest-path driver/Cargo.toml    # 仮想コントローラードライバー（Rust）
```

変更にあたって守ることは [CONTRIBUTING.md](../CONTRIBUTING.md) を参照してください。

## ライセンス

ライセンスは MIT です（[LICENSE](../LICENSE)）。pyopenvr と OpenVR SDK にはそれぞれのライセンス（BSD-3-Clause）が引き続き適用されます（[NOTICE.md](../NOTICE.md)）。

ASTAROT の内部コードネームと同じく、名前はアスタロトに仕えるとされる悪魔から取りました（[kein5/astarot#689](https://github.com/kein5/astarot/issues/689)）。『真正奥義書（Grimorium Verum）』では Sergulath はネビロスの配下に挙げられています。名前に超自然的な意味はありません。
