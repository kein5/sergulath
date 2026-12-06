# スタンドアロンのヘッドセットへ SSH で届く（`sergulath frame`）

`sergulath frame overlays` は、スタンドアロンのヘッドセット自身のシステムオーバーレイ（Steam Frame は自身で SteamVR を動かしています）を SSH 越しに読みます。PC 側のコマンドは読み取りだけです。スクリプトはヘッドセットの `python3` へ標準入力で渡し、画像はヘッドセット上の一時フォルダーに置いて、コピー後に消します。ヘッドセットへ何もインストールしません。

下記の初回設定が、ヘッドセット側で要る唯一の変更です：**`authorized_keys` への1行の追加**で、これは利用者自身が行います。

## 用意するもの

- ヘッドセットが PC から届くこと（元の設定では Frame の USB Wi-Fi リンクを使います）。ユーザー `steamos` で SSH ログインを受け付けること（このユーザー名は Steam Frame では Valve により固定です）。接続が断られる場合、そのヘッドセットでは SSH がまだ有効になっていません。有効化はヘッドセット側の操作で、この道具の範囲外です。
- そのリンクでの Frame のアドレス。組み込みの既定値 `10.35.78.1` は、作者の Frame の USB Wi-Fi リンクでのアドレスです。自分のものは `--host` で渡してください。
- 登録の段で一度だけ手元で打つための、`steamos` アカウントのパスワード。SERGULATH がそれを見たり保存したりすることはありません。

## 1. PC に専用の鍵を作る

```sh
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_steamframe -C sergulath-steamframe
```

パスフレーズは空にしてください。この道具は無人で動き、この鍵を `IdentitiesOnly=yes` で渡します。`--identity` の既定値は `~/.ssh/id_ed25519_steamframe` で、別のファイルも指定できます。

## 2. 公開鍵をヘッドセットに登録する

公開鍵をヘッドセットの `~/.ssh/authorized_keys` へ追加します。`steamos` のパスワードを自分の端末で一度だけ聞かれます：

```sh
cat ~/.ssh/id_ed25519_steamframe.pub | ssh steamos@<FRAMEのアドレス> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

`<FRAMEのアドレス>` は自分の Frame のアドレスに置き換えてください（元の設定では `10.35.78.1` でした）。ヘッドセット側の変更はこれだけです。

## 3. 確認する

```sh
ssh -i ~/.ssh/id_ed25519_steamframe steamos@<FRAMEのアドレス> true   # パスワードを聞かれなければよい
sergulath frame --host <FRAMEのアドレス> overlays
```

`frame overlays` がヘッドセットのシステムオーバーレイ（有無、表示、アルファ）を一覧すれば完了です。既定の鍵パスを使い、Frame が既定のアドレスにあれば `--host` と `--identity` は省略できます。それは作者の環境の話で、すべての Frame の性質ではありません。

## 補足

- ヘッドセット上で動くプローブは `/opt/steamvr/bin/linuxarm64/libopenvr_api.so` を読みます。SteamVR の場所が違うヘッドセットでは、PC 側で `SERGULATH_FRAME_OPENVR_LIB` を設定する（SSH 越しに `SERGULATH_OPENVR_LIB` として転送されます）か、ヘッドセット側の環境で `SERGULATH_OPENVR_LIB` を設定してください。
- アクセスを取り消すのも同じ1行です。ヘッドセットの `~/.ssh/authorized_keys` から `sergulath-steamframe` の行を消してください。
