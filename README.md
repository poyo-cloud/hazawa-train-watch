# 羽沢 新幹線ウォッチ

第二羽沢跨線橋で夫婦が新幹線を観察するためのWebアプリ。時刻表に基づく推定でありリアルタイム走行位置ではありません。

## 初回設定
1. Settings → Secrets and variables → Actions → New repository secret。名前 TIMETABLE_PASSWORD、値は家族だけが知る16文字以上の合言葉。
2. Settings → Pages → Source → GitHub Actions。
3. Actions → 時刻表更新と公開 → Run workflow。
4. 成功後に公開URLを開き、合言葉を入力。時刻表データは AES-256-GCM で暗号化されます。

上下線とも新横浜駅基準で初期150秒、15秒刻みで補正可能。運転日不明時は取得失敗として扱います。公開ページのコードは誰でも閲覧でき、合言葉の強度がデータ保護に重要です。
実データの取得・解析は未検証です。利用条件を確認のうえ利用してください。GitHub Actionsの定期実行は週2回、必要に応じ手動更新できます。
