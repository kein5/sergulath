# トラブルシューティング

初回の実行でつまずきやすい点と、終了コードの意味をまとめます。

終了コードは `0` が完了、`1` が条件未達または機能を利用できない場合、`2` が使い方の誤り、`3` が SteamVR を利用できない場合、`4` が失敗です。`driver run` と `hmd run` は既定で子コマンドの終了コードを返します。子コマンドを始められないときは何も変えずに `2` を返します。復旧に失敗すると、標準エラーに理由と子の終了値（`child_exit`）を出します。`--` の前に `--strict-restore` を指定した場合だけ、復旧失敗時は `4` を優先します。

## ダッシュボードを閉じた直後のボタン入力が届かない

既定では閉鎖だけで成功します。ボタンを押す前に次のコマンドの終了コードを確認してください。

```sh
sergulath controller dashboard close --require-input --format json
```

3 秒以内に同じ確認で `open: false` と `apps_get_input: true` がそろい、終了コードが 0 のときだけ次に進みます。時間切れ（終了コード 1）の場合は、最後の確認結果からダッシュボードが再表示されたか、入力がまだ使えないかを調べられます。

## 「SteamVR is not running」（終了コード 3）

読み取りだけのコマンドは SteamVR を自分では起動しません。

```sh
sergulath steamvr status     # 動いているか、版はいくつか、ヘッドセットはつながっているか
sergulath steamvr start      # Steam 経由で SteamVR を起動する（これが正規の経路）
sergulath steamvr wait       # ヘッドセットの接続かトラッキングまで待つ
```

SteamVR は、プロセスが起動してから接続を受け付けるまでに数秒かかります。`steamvr start` と `steamvr wait` はその間も待ちます。ほかのコマンドは、早すぎると終了コード 4 で終わり、SteamVR がまだ起動の途中かもしれないと表示します。

Linux では、先に Steam 自体が起動してサインインしている必要があります。Linux の SteamVR は Steam Linux Runtime の中で動き、compositor は Steam の起動サービス経由で立ち上がります。`vrstartup.sh` を直接起動しても動きません。

SteamVR が起動しないときは、エラー（終了コード 4）が、Steam の `logs` フォルダーにある起動ログに出ていた原因を示します。Steam の起動サービスにつながらない（Steam が起動していないか、サインインしていない）、ヘッドセットが見つからない（`Hmd Not Found (108)`）、Linux の Wayland で compositor がヘッドセット用のディスプレイを DRM リースで受け取れない（`VRInitError_Compositor_CannotDRMLeaseDisplay`）のどれかです。どれでもないときは、読むべき `vrstartup.txt` の場所を示します。SteamVR の設定を変えた後だった場合（`hmd on`、`view open`、`settings set --restart`）は、続く行に、その変更を元に戻すコマンドも出ます。

## 「ここでは使えない」と言われる（終了コード 1、`"status": "unsupported"`）

一部の機能は片方の OS にしかないか（例：`audio` は Windows では WASAPI ループバック、Linux では PulseAudio/PipeWire）、マシン側の用意が要ります：

- **ウィンドウの撮影**（`view save`、`caption check --view`）にはディスプレイが要ります。Linux では X ディスプレイ（Wayland デスクトップの XWayland でよい）が必要で、`DISPLAY` が無ければ使えません。
- **アプリのボタンを押す操作**（`app press`、`caption sample`）には、Windows では UI Automation、Linux では AT-SPI が要ります。Linux ではシステムの Python に AT-SPI バインディング（Debian では python3-gi と gir1.2-atspi-2.0、他では python-gobject と at-spi2-core）が必要です。持っている Python を `SERGULATH_ATSPI_PYTHON` で指せます。アプリが `NO_AT_BRIDGE=1` で動いていてはいけません（`sergulath app start` はそれを取り除きます）。
- **`upgrade check`** は Windows と Linux だけです。

## 仮想コントローラードライバーが読み込まれない

SteamVR がドライバーを読むのは起動時だけです。SERGULATH のドライバーは確認の間だけ登録します（守ること3）：

```sh
sergulath driver status       # ビルド済みか、配置済みか、登録済みか
sergulath driver build        # 最初に1回。Windows のツールチェインは README を参照
sergulath driver register --restart
# …確認を実行…
sergulath driver unregister --restart
```

`driver register --restart` はドライバーが応答するまで待ち、応答がなければ終了コード `4` で終わります。その場合も、ドライバーは `driver unregister` で解除するまで登録されたままです。

1つのコマンドに登録を任せる方法もあります：`sergulath driver run --restart -- <コマンド>` は未登録の場合だけ実行でき、失敗時も解除を試みます。中断時は自分の登録かどうか確認してから手動で解除してください。ドライバーは SteamVR を動かす PC でビルドしてください（Linux ではランタイムがホストの C ライブラリを使う場合があります）。チェックアウトはホームフォルダーの下に置いてください。

## オーバーレイが「見つからない」、または画素が空

- アプリは動いていますか。キーは合っていますか。キーはプロファイル由来です（`sergulath profiles`、または自分のプロファイルファイル）。実際に何があるかは `sergulath overlay --placement` で見られます。
- Steam Frame などのヘッドセットが**スタンバイ中**だと、オーバーレイの画素は取れず、ヒットテストにも答えず、VR表示は一色（黒か灰色）になります。これは読み取りの失敗ではなくヘッドセットの状態です。起こすか、仮想ヘッドセットの下で確認してください（`sergulath hmd run --with-driver -- ...`）。仮想ヘッドセットも、約5分でスタンバイに入ります（2026-12-04、SteamVR 2.19.6 で実測。SteamVR の起動からではなく、最後に OpenVR のアプリが起動してから 300 秒）。そのあと、オーバーレイによってはスタンバイ前の画素を返し続けます。そこで `overlay --save` と `caption check` は先にヘッドセットの状態を確かめ、スタンバイ中なら画素を読まず、記録に `"headset": "standby"` を付けて終了コード 1 で終わります。
- VR表示は、ヘッドセットが**トラッキングを見失った**ときも一色になります。机に置いた Frame はそうなります。その場合 `view save` は画像を空として記録し、終了コード 1 で終わります。仮想ヘッドセットの下では、VR表示は SteamVR 2.19.4 では黒いまま（null ドライバーがミラーを渡さない）で、2.19.6 ではシーンが映ります。`view save --headset` はどちらの版でも仮想ヘッドセットの下で使えるので、こちらを使います。
- 字幕オーバーレイは最後の行から数秒で消えるので、サンプルを止めた直後は `caption check` が「表示中だが透明」と見ることがあります。

## 他のコマンドが実行を断る：PC のロック（終了コード 4）

SteamVR を起動・終了・再起動するコマンドと、そのヘッドセット・ドライバー・設定を変えるコマンドは、PC ごとに1つの利用権を共有します。別の作業フォルダーがそれを持っている間は、そのコマンドが終わるか、変更が戻される（`hmd off`、`view close`、`chaperone restore`、`settings restore`）まで断られます。断りの文面には、残っている変更を戻すコマンドが新しい変更から順に出ます。owner として表示されたフォルダーで実行してください。

```sh
sergulath lock status          # 誰が、いつから持っているか
sergulath lock diagnose        # なぜ残っているか、所有者が次に何をするか
sergulath lock release --force --lease-id ID
```

`lock diagnose` は読み取りだけを行い、次にすることを1つ示します。記録されたプロセスがまだ動いている可能性があるときや、記録から判断できないときは、元に戻すコマンドを出しません。強制解除の後などに、まだ戻していないのに利用権から消えた変更も表示します。探すのは、今いるフォルダーと、利用権に記録されたフォルダーです。そうした変更を戻すかどうかは、変更した本人が決めます。設定の変更には、値が変わったままか（still changed）、もう戻っているか（already back）、別の値になっているか（now a different value）を添えます。別の値になっているときに元に戻すと、その値も失われます。`chaperone apply` には、プレイエリアが変更前と同じかどうかを添えます。終了コードは、そこに何も残っていなければ 0、残っているか確認が要るときは 1、必要なものを読めないときは 4 です。調べていない項目は `not checked` の行に出ます。終了コード 0 でも、PC 全体が元に戻ったとは限りません。

`driver run`、`hmd on --with-driver`、`hmd run --with-driver` が途中で止まると、ドライバーが登録されたまま残ることがあります。`lock diagnose` は、どのフォルダーで実行しても、後から別のコマンドが動いていても、これを見つけます。表示するのは、ドライバーのフォルダーと、登録した作業フォルダーです。SteamVR が次に起動するとそのドライバーを読み込むため、片付くまでは元に戻すコマンドを出しません。まず `sergulath driver status` で確かめます。自分の登録なら、登録したときと同じ SERGULATH のチェックアウトで `sergulath driver unregister` を実行し、もう一度 `sergulath lock diagnose` で次にすることを確かめてください。`driver register` で登録したドライバーは表示しません。途中で止まったコマンドは、SteamVR を終了したままにすることもあります。`lock diagnose` の `SteamVR` の行に、いま動いているかどうかが出ます。先に元に戻すものや確かめるものがなければ、`sergulath steamvr start` も示します。SteamVR が動いているはずのときだけ実行してください。`hmd off` が設定を戻した後で止まると、仮想ヘッドセット用のプレイエリアが SteamVR のファイルに残ることがあります。その場合 `lock diagnose` は、そのフォルダーでもう一度 `sergulath hmd off` を実行するように示します。

`lock release --force` は、所有者のセッションが終了したことを確かめてから使います。`ID` には、`lock status` に出た `lease_id` を指定します。予約が変わっていたら、もう一度確かめてください。通常の予約を解除しても設定は戻りません。sleep 試験の前に写しを復元してください。sleep の予約は復旧の確認が済むまで残ります。

利用権のファイルがあるのに読めないときは、`lock status`、`sleep status` と、利用権が要るすべてのコマンドが終了コード 4 で止まり、ファイルには触りません。まだ戻していない変更が記録されている可能性があるためです。`lock release --force` も断ります。まず、もう一度実行してください。それでも読めないときは、SERGULATH をすべて終了してからファイルを開きます。残っている部分から、変更したフォルダーが分かることがあります。ファイルを別の場所へ移し、そのフォルダーで `sergulath lock diagnose` を実行します。見つかった変更は、上に挙げたコマンドで新しいものから順に元に戻してください。フォルダー名が残っていなければ、SERGULATH を使うフォルダーを1つずつ確かめます。

## `frame overlays` がヘッドセットに届かない

`frame overlays` は、指定したオーバーレイが 1 つも見つからないか、`--save` で保存できる画像がなければ `1`、ヘッドセット側の OpenVR 初期化失敗（`init_error`）で `3` を返します。`4` を返すのは、インターフェースを取得できないとき（`interface_error`）、一部のオーバーレイを読む前に読み取りが止まったとき（`unread`）、画像を PC へコピーできないとき（`copy_error`）です。

`--save` を付けると、画像はまずヘッドセットの一時フォルダー（`/tmp/sergulath.*`）に書かれ、コピーのあとで消されます。接続が切れたなどの理由で消せなかったときは、フォルダー名と理由を標準エラーに表示します。これだけでは終了コードは変わりません。終了コードが示すのは、オーバーレイの状態と画像を PC で受け取れたかどうかです。フォルダーには、ヘッドセットに表示されていた画像が残っていることがあります。ヘッドセットにまた接続できるようになったら、SSH でそのフォルダーを消してください。

独自の `suite run` ケースでこれらの診断に一致する `unsupported_when` を指定している場合は、条件を確認してください。この判定は終了コード `1` のときだけ行います。既定では `3` と `4` はケース失敗となり、リセットが設定されていれば実行されます。ステップの `exit` にコードを追加すると、同じコードを返すほかの失敗も許容されます。実行対象外にはなりません。

`sergulath frame` はスタンドアロンのヘッドセットへ SSH で話しかけます。[docs/frame-setup.ja.md](frame-setup.ja.md) の設定（専用の鍵、ヘッドセットのアドレス `--host`（既定値は作者の Frame のもの）、鍵の登録）が要ります。これらのコマンドはヘッドセット側に何もインストールせず、変更もしません。

## それでも解決しないとき

コマンドと終了コードと `--format json` の出力（記録には部屋やデスクトップやファイル名が写ることがあるので、 private な部分は消してから）を添えて、OS、SteamVR の版、ヘッドセットと一緒に Issue を開いてください。
