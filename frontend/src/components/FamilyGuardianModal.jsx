import React, { useState } from 'react';
import {
  Users,
  X,
  ShieldAlert,
  Send,
  MessageSquareHeart,
  ExternalLink,
  Settings,
  Sparkles,
  Trash2,
  Copy,
  Check
} from 'lucide-react';

const API_BASE = 'http://127.0.0.1:8001';

export default function FamilyGuardianModal({
  isOpen,
  onClose,
  dashboardData,
  onRefreshDashboard
}) {
  // 真實 LINE Messaging API 綁定狀態
  const [showLineConfig, setShowLineConfig] = useState(false);
  const [lineTokenInput, setLineTokenInput] = useState('');
  const [lineUserIdInput, setLineUserIdInput] = useState('');
  const [lineStatusMsg, setLineStatusMsg] = useState(null);
  const [isLineBusy, setIsLineBusy] = useState(false);
  const [pushingNotifId, setPushingNotifId] = useState(null);
  const [copiedNotifId, setCopiedNotifId] = useState(null);

  if (!isOpen) return null;

  const notifications = dashboardData?.notifications || [];
  const lineConfig = dashboardData?.line_config || {};

  const handleDeleteNotification = async (notifId) => {
    try {
      await fetch(`${API_BASE}/api/family/notifications/${notifId}`, {
        method: 'DELETE'
      });
      if (onRefreshDashboard) onRefreshDashboard();
    } catch (err) {
      console.error('Delete notification failed:', err);
    }
  };

  const handleClearAllNotifications = async () => {
    try {
      await fetch(`${API_BASE}/api/family/notifications`, {
        method: 'DELETE'
      });
      if (onRefreshDashboard) onRefreshDashboard();
    } catch (err) {
      console.error('Clear notifications failed:', err);
    }
  };

  // 儲存並驗證 LINE Messaging API Channel Access Token
  const handleSaveAndVerifyLine = async (e) => {
    e.preventDefault();
    if (!lineTokenInput.trim()) {
      setLineStatusMsg({
        type: 'error',
        text: '請先貼上 LINE Messaging API 的 Channel Access Token（長期權杖）'
      });
      return;
    }
    setIsLineBusy(true);
    setLineStatusMsg({ type: 'loading', text: '正在連線至 LINE 官方伺服器驗證官方帳號...' });
    try {
      const res = await fetch(`${API_BASE}/api/family/line/config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          channel_access_token: lineTokenInput.trim(),
          default_user_id: lineUserIdInput.trim()
        })
      });
      const data = await res.json();
      if (data.verify?.ok) {
        setLineStatusMsg({
          type: 'success',
          text: data.verify.message
        });
        setLineTokenInput('');
        if (onRefreshDashboard) onRefreshDashboard();
      } else {
        setLineStatusMsg({
          type: 'error',
          text: data.verify?.error || '驗證失敗，請確認 Channel Access Token 是否正確'
        });
      }
    } catch (err) {
      setLineStatusMsg({
        type: 'error',
        text: `連線失敗：${err.message}`
      });
    } finally {
      setIsLineBusy(false);
    }
  };

  // 發送真實 LINE 測試卡片推播
  const handleTestRealLinePush = async () => {
    setIsLineBusy(true);
    setLineStatusMsg({ type: 'loading', text: '正在發送真實 LINE Flex 測試卡片至手機...' });
    try {
      const res = await fetch(`${API_BASE}/api/family/line/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          channel_access_token: lineTokenInput.trim() || '',
          default_user_id: lineUserIdInput.trim() || ''
        })
      });
      const data = await res.json();
      if (data.ok) {
        setLineStatusMsg({
          type: 'success',
          text: `🎉 ${data.message}`
        });
      } else {
        setLineStatusMsg({
          type: 'error',
          text: `⚠️ ${data.error || '測試推播未通過，請確認已設定 LINE Channel Access Token 且已加官方帳號為好友'}`
        });
      }
    } catch (err) {
      setLineStatusMsg({
        type: 'error',
        text: `發送失敗：${err.message}`
      });
    } finally {
      setIsLineBusy(false);
    }
  };

  // 一鍵自動部署 LINE 官方帳號六宮格圖文選單 (Rich Menu) ＋ 推播互動式服務選單卡片
  const handleDeployRichMenu = async () => {
    setIsLineBusy(true);
    setLineStatusMsg({
      type: 'loading',
      text: '正在自動繪製 2500x1686 六宮格圖文選單並部署至您的 LINE 官方帳號...'
    });
    try {
      const res = await fetch(`${API_BASE}/api/family/line/richmenu`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          channel_access_token: lineTokenInput.trim() || '',
          default_user_id: lineUserIdInput.trim() || ''
        })
      });
      const data = await res.json();
      if (data.ok) {
        setLineStatusMsg({
          type: 'success',
          text: data.message
        });
      } else {
        setLineStatusMsg({
          type: 'error',
          text: `⚠️ ${data.error || '部署圖文選單失敗'}`
        });
      }
    } catch (err) {
      setLineStatusMsg({
        type: 'error',
        text: `部署失敗：${err.message}`
      });
    } finally {
      setIsLineBusy(false);
    }
  };

  // 針對單筆通知卡片推播至真實 LINE Bot
  const handlePushNotifToLineBot = async (notif) => {
    setPushingNotifId(notif.id);
    try {
      const res = await fetch(`${API_BASE}/api/family/line/push`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          notif_id: notif.id
        })
      });
      const data = await res.json();
      if (data.ok) {
        setLineStatusMsg({
          type: 'success',
          text: `📲 「${notif.doc_title}」${data.message}`
        });
        if (onRefreshDashboard) onRefreshDashboard();
      } else {
        // 若尚未綁定 Token，自動展開設定面板並提示可先用免 Token 的「開啟 LINE 轉傳」
        setShowLineConfig(true);
        setLineStatusMsg({
          type: 'error',
          text: `⚠️ ${data.error || '尚未綁定 LINE 官方帳號 Token'}（您可直接點擊旁邊的「💬 開啟 LINE 轉傳給家屬」免設定立即傳送！）`
        });
      }
    } catch (err) {
      setLineStatusMsg({
        type: 'error',
        text: `推播失敗：${err.message}`
      });
    } finally {
      setPushingNotifId(null);
    }
  };

  // 直接喚起電腦／手機原生 LINE App（不跳轉 www.line.me/tw 網頁、不使用會造成問號 ???? 的舊版 line://msg/text/）＋ 自動複製 UTF-8 中文訊息 ＋ 同步透過官方帳號推播
  const handleOpenNativeLineShare = async (text, guardianName = '', guardianRelation = '', pushBot = true) => {
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(text);
      }
    } catch {
      // ignore clipboard error
    }

    const isMobile = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent || '');
    if (isMobile) {
      window.location.href = `https://line.me/R/share?text=${encodeURIComponent(text)}`;
      return;
    }

    try {
      const res = await fetch(`${API_BASE}/api/family/line/open`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text,
          guardian_name: guardianName,
          guardian_relation: guardianRelation,
          push_bot: pushBot
        })
      });
      const data = await res.json();
      if (data.ok) {
        setLineStatusMsg({
          type: 'success',
          text: data.message
        });
      }
    } catch {
      setLineStatusMsg({
        type: 'success',
        text: '✅ 已將完整繁體中文訊息複製到剪貼簿，請直接於 LINE 聊天室按 Cmd+V / Ctrl+V 貼上傳送！'
      });
    }
  };

  const handleCopyLineText = async (notifId, text) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedNotifId(notifId);
      setTimeout(() => setCopiedNotifId(null), 2000);
    } catch (err) {
      console.error('Copy failed:', err);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4 backdrop-blur-sm">
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-3xl bg-white shadow-2xl border border-slate-200">
        {/* Top Header */}
        <div className="flex items-center justify-between bg-[#16383a] px-6 py-5 text-white">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-teal-500/20 text-teal-200">
              <Users className="h-6 w-6" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-xl font-bold">家屬守護網（雙向互動與防詐把關看板）</h3>
                <span className="rounded-full bg-amber-400/20 px-3 py-0.5 text-xs font-semibold text-amber-200 border border-amber-300/30">
                  鐵三角防護：長輩操作・AI解讀・家人把關
                </span>
              </div>
              <p className="text-sm text-teal-100/80 mt-0.5">
                遇到高風險可疑通知時系統自動即時推播家屬；一般文件亦可一鍵透過真實 LINE 傳送並接收家人安心回覆
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-full bg-white/10 p-2 text-white hover:bg-white/20"
          >
            <X className="h-6 w-6" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6 bg-[#f6f8f7]">
          {/* 初次使用必看：掃描 QR Code 加入 LINE 官方帳號卡片 */}
          {(() => {
            const botBasicId = lineConfig.bot_info?.basicId || '@375dxjgp';
            const botName = lineConfig.bot_info?.displayName || '銀齡家屬守護網';
            const cleanId = botBasicId.replace(/^@/, '');
            const addFriendUrl = `https://line.me/R/ti/p/%40${cleanId}`;
            const officialQrUrl = `https://qr-official.line.me/gs/M_${cleanId}_GW.png`;
            const fallbackQrUrl = `https://api.qrserver.com/v1/create-qr-code/?size=240x240&margin=8&data=${encodeURIComponent(addFriendUrl)}`;

            return (
              <div className="rounded-3xl border-2 border-[#06C755]/40 bg-white p-5 sm:p-6 shadow-sm">
                <div className="grid grid-cols-1 gap-6 md:grid-cols-12 items-center">
                  {/* 左側：初次使用三步驟說明與一鍵加入按鈕 */}
                  <div className="md:col-span-8 space-y-3.5">
                    <div className="inline-flex items-center gap-2 rounded-full bg-[#06C755]/15 px-3.5 py-1 text-xs font-extrabold text-[#05943f]">
                      <span>👋 第一次使用嗎？請先讓長輩與家人掃碼加入官方帳號</span>
                    </div>

                    <h4 className="text-xl sm:text-2xl font-extrabold text-slate-900 leading-snug">
                      📱 手機掃描右側 QR Code，立即加入「{botName}」LINE 官方帳號
                    </h4>

                    <div className="space-y-2 text-sm text-slate-700">
                      <div className="flex items-start gap-2.5">
                        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#0f5c5c] text-xs font-bold text-white mt-0.5">
                          1
                        </span>
                        <p>
                          <strong>掃碼加好友：</strong>打開手機相機或 LINE 條碼掃描器，掃描右側 QR Code（或搜尋 ID：<code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono font-bold text-[#0f5c5c]">{botBasicId}</code>）加入好友。
                        </p>
                      </div>
                      <div className="flex items-start gap-2.5">
                        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#0f5c5c] text-xs font-bold text-white mt-0.5">
                          2
                        </span>
                        <p>
                          <strong>即時接收防詐與導讀卡片：</strong>長輩在網頁點選「用 LINE 傳給家人」或拍到可疑通知單時，LINE 會自動收到彩色導讀卡片，點卡片上的綠鈕即可轉傳給任何親友！
                        </p>
                      </div>
                      <div className="flex items-start gap-2.5">
                        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#0f5c5c] text-xs font-bold text-white mt-0.5">
                          3
                        </span>
                        <p>
                          <strong>LINE 直接拍照與雙向回覆：</strong>您也可以直接在 LINE 聊天室傳送金融單據照片進行 AI 導讀，或直接打字回覆長輩（網頁會自動同步顯示）！
                        </p>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2.5 pt-1">
                      <a
                        href={addFriendUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-2 rounded-xl bg-[#06C755] px-4 py-2.5 text-sm font-extrabold text-white shadow-sm hover:bg-[#05b04b] transition"
                      >
                        <ExternalLink className="h-4 w-4" />
                        點此直接加入 LINE 好友（{botBasicId}）
                      </a>

                      <button
                        type="button"
                        onClick={() => handleCopyLineText('bot_id', botBasicId)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-xs font-bold text-slate-700 hover:bg-slate-100 transition"
                      >
                        {copiedNotifId === 'bot_id' ? (
                          <>
                            <Check className="h-4 w-4 text-emerald-600" />
                            已複製 ID：{botBasicId}
                          </>
                        ) : (
                          <>
                            <Copy className="h-4 w-4 text-slate-500" />
                            複製官方帳號 ID（{botBasicId}）
                          </>
                        )}
                      </button>
                    </div>
                  </div>

                  {/* 右側：高對比 LINE 官方帳號 QR Code 掃描區 */}
                  <div className="md:col-span-4 flex flex-col items-center justify-center rounded-2xl border-2 border-emerald-200 bg-[#f0fdf4] p-4 text-center">
                    <div className="rounded-2xl bg-white p-3 shadow-sm border border-emerald-100">
                      <img
                        src={officialQrUrl}
                        onError={(e) => {
                          e.currentTarget.onerror = null;
                          e.currentTarget.src = fallbackQrUrl;
                        }}
                        alt={`${botName} LINE QR Code`}
                        className="h-40 w-40 sm:h-44 sm:w-44 object-contain mx-auto"
                      />
                    </div>
                    <p className="mt-2.5 text-sm font-extrabold text-[#16383a]">
                      {botName}
                    </p>
                    <p className="text-xs font-mono font-bold text-[#05943f]">
                      LINE ID：{botBasicId}
                    </p>
                    <span className="mt-1.5 inline-block rounded-full bg-white px-3 py-0.5 text-[11px] font-bold text-slate-600 border border-emerald-200">
                      📲 請用手機相機或 LINE 掃描
                    </span>
                  </div>
                </div>
              </div>
            );
          })()}

          {/* 真實 LINE 綁定與推播中心 */}
          <div className="rounded-2xl border-2 border-[#06C755]/40 bg-gradient-to-r from-[#f0fdf4] to-white p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#06C755] text-white font-black text-base shadow-sm">
                  LINE
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-base font-extrabold text-slate-900">
                      真實 LINE 雙軌連動（一鍵喚起 LINE 分享 ＋ 官方帳號 Bot 自動推播）
                    </h4>
                    {lineConfig.has_token ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#06C755] px-2.5 py-0.5 text-xs font-bold text-white">
                        ● 已綁定真實 LINE 官方帳號：{lineConfig.bot_info?.displayName || '已啟用'}
                        {lineConfig.bot_info?.basicId ? ` (${lineConfig.bot_info.basicId})` : ''}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-bold text-emerald-800">
                        ● 免設定「開啟 LINE 轉傳」已就緒（亦可綁定 LINE Bot 自動背景推播）
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-600 mt-0.5">
                    點擊下方任一通知的「<strong>💬 開啟 LINE 轉傳給家屬</strong>」可直接喚起電腦／手機 LINE 傳給家人；若綁定 LINE Messaging API，偵測到詐騙時更會自動推播彩色防詐卡片至家屬手機！
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {lineConfig.has_token && (
                  <>
                    <button
                      type="button"
                      disabled={isLineBusy}
                      onClick={handleDeployRichMenu}
                      className="flex items-center gap-1.5 rounded-xl bg-[#0f5c5c] px-3.5 py-2 text-xs font-bold text-white shadow-sm hover:bg-[#0b4646] disabled:opacity-50"
                    >
                      <Sparkles className="h-4 w-4" />
                      📋 一鍵部署／推播六大功能選單
                    </button>
                    <button
                      type="button"
                      disabled={isLineBusy}
                      onClick={handleTestRealLinePush}
                      className="flex items-center gap-1.5 rounded-xl bg-[#06C755] px-3.5 py-2 text-xs font-bold text-white shadow-sm hover:bg-[#05b04b] disabled:opacity-50"
                    >
                      <Send className="h-3.5 w-3.5" />
                      發送測試推播
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => setShowLineConfig(!showLineConfig)}
                  className="flex items-center gap-1.5 rounded-xl border border-emerald-700/30 bg-white px-3.5 py-2 text-xs font-bold text-emerald-900 hover:bg-emerald-50"
                >
                  <Settings className="h-4 w-4" />
                  {showLineConfig ? '收起設定與選單預覽' : '設定 LINE 帳號／預覽功能選單'}
                </button>
              </div>
            </div>

            {lineStatusMsg && (
              <div
                className={`mt-3 rounded-xl px-4 py-2.5 text-xs font-bold border ${
                  lineStatusMsg.type === 'success'
                    ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
                    : lineStatusMsg.type === 'error'
                    ? 'bg-rose-50 border-rose-300 text-rose-800'
                    : 'bg-sky-50 border-sky-200 text-sky-900'
                }`}
              >
                {lineStatusMsg.text}
              </div>
            )}

            {showLineConfig && (
              <form
                onSubmit={handleSaveAndVerifyLine}
                className="mt-4 rounded-xl border border-emerald-200 bg-white p-4 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-bold text-slate-800">
                    🔑 綁定 LINE Messaging API（取代已停用的 LINE Notify，每月免費 200 則真實手機推播）：
                  </p>
                  <a
                    href="https://developers.line.biz/console/"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs font-bold text-[#06C755] hover:underline"
                  >
                    前往 LINE Developers 免費取得 Token <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold text-slate-600 mb-1">
                      Channel Access Token (Long-lived 長期權杖) *
                    </label>
                    <input
                      type="password"
                      placeholder={
                        lineConfig.has_token
                          ? `目前已綁定 (${lineConfig.masked_token})，輸入新權杖可覆蓋`
                          : '貼上 LINE Messaging API 的 Channel access token...'
                      }
                      value={lineTokenInput}
                      onChange={(e) => setLineTokenInput(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-600 mb-1">
                      指定家屬 User ID（選填，不填則廣播給所有好友）
                    </label>
                    <input
                      type="text"
                      placeholder={lineConfig.default_user_id || '選填（U 開頭 33 碼，可留空）'}
                      value={lineUserIdInput}
                      onChange={(e) => setLineUserIdInput(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <p className="text-[11px] text-slate-500">
                    💡 小技巧：<strong>不需填寫 User ID</strong>！只要家屬用手機 LINE 掃描您的官方帳號 QR Code 加為好友，系統就會透過 Broadcast 廣播把防詐警報卡片推播給所有家屬！
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="submit"
                      disabled={isLineBusy}
                      className="rounded-lg bg-[#0f5c5c] px-4 py-2 text-xs font-bold text-white hover:bg-[#0b4646] disabled:opacity-50"
                    >
                      🔌 儲存並驗證 LINE 官方帳號
                    </button>
                    <button
                      type="button"
                      disabled={isLineBusy}
                      onClick={handleDeployRichMenu}
                      className="rounded-lg bg-teal-800 px-4 py-2 text-xs font-bold text-white hover:bg-teal-900 disabled:opacity-50"
                    >
                      📋 一鍵部署六宮格圖文選單＋推播互動選單
                    </button>
                    <button
                      type="button"
                      disabled={isLineBusy}
                      onClick={handleTestRealLinePush}
                      className="rounded-lg bg-[#06C755] px-4 py-2 text-xs font-bold text-white hover:bg-[#05b04b] disabled:opacity-50"
                    >
                      📲 發送真實 LINE 測試卡片
                    </button>
                  </div>
                </div>

                {/* 六宮格圖文選單預覽與原圖下載 */}
                <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <span className="text-xs font-bold text-slate-700">
                      🎨 官方帳號專屬「六宮格圖文選單（Rich Menu 2500×1686）」預覽：
                    </span>
                    <a
                      href={`${API_BASE}/api/family/line/richmenu-image`}
                      download="silver_finance_richmenu_2500x1686.png"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-xs font-bold text-[#0f5c5c] hover:underline"
                    >
                      ⬇ 下載高解析度選單圖檔 (PNG)
                    </a>
                  </div>
                  <img
                    src={`${API_BASE}/api/family/line/richmenu-image`}
                    alt="銀齡家屬守護網六宮格圖文選單"
                    className="w-full max-h-56 object-contain rounded-lg border border-slate-300 bg-white"
                  />
                </div>
              </form>
            )}
          </div>

          {/* Live Notifications Feed & Real LINE Two-Way Reply */}
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-lg font-bold text-slate-800">
                家屬端即時收到的通知與 LINE 雙向回覆紀錄
              </h4>
              {notifications.length > 0 && (
                <button
                  type="button"
                  onClick={handleClearAllNotifications}
                  className="inline-flex items-center gap-1 rounded-xl border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-bold text-rose-700 hover:bg-rose-100 transition"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  清空全部通知紀錄
                </button>
              )}
            </div>

            {notifications.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center space-y-2">
                <p className="text-base font-bold text-slate-700">
                  目前尚無家屬推播與雙向回覆紀錄
                </p>
                <p className="text-xs text-slate-500 max-w-lg mx-auto">
                  當長輩於導讀畫面點選「用 LINE 傳給家人」、系統攔截到高風險可疑文件，或家屬直接從手機 LINE 官方帳號傳訊回覆時，雙向對話會即時顯示於此。
                </p>
              </div>
            ) : (
              notifications.map((notif) => (
                <div
                  key={notif.id}
                  className={`rounded-2xl border p-5 shadow-sm transition ${
                    notif.is_scam
                      ? 'border-rose-300 bg-rose-50/70'
                      : 'border-slate-200 bg-white'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2.5">
                      {notif.is_scam ? (
                        <span className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1 text-xs font-bold text-white">
                          <ShieldAlert className="h-4 w-4" />
                          高風險可疑文件警報
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 rounded-lg bg-[#0f5c5c] px-3 py-1 text-xs font-bold text-white">
                          一般文件協助確認
                        </span>
                      )}
                      <span className="text-lg font-bold text-slate-900">{notif.doc_title}</span>
                      <span className="text-xs text-slate-500">{notif.timestamp}</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {notif.line_pushed && (
                        <span className="rounded-full bg-[#06C755] px-3 py-1 text-xs font-bold text-white">
                          ✓ 已推播至真實 LINE
                        </span>
                      )}
                      <span className="rounded-full bg-white px-3 py-1 text-xs font-semibold text-teal-900 border border-teal-200">
                        狀態：{notif.status}
                      </span>
                      <button
                        type="button"
                        onClick={() => handleDeleteNotification(notif.id)}
                        title="刪除此筆通知紀錄"
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-white px-2.5 py-1 text-xs font-semibold text-rose-600 hover:bg-rose-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        刪除
                      </button>
                    </div>
                  </div>

                  <p className="mt-2.5 text-base text-slate-700 font-medium">{notif.summary}</p>

                  {notif.five_questions?.what_is_it && (
                    <details className="mt-2.5 rounded-xl border border-teal-200 bg-white/80 px-3.5 py-2.5 text-sm text-slate-700">
                      <summary className="cursor-pointer font-bold text-[#0f5c5c] select-none">
                        📖 已隨附「五題白話導讀」（轉傳時將一併發送給家人，點擊可預覽）
                      </summary>
                      <div className="mt-2 space-y-1.5 border-t border-slate-100 pt-2 text-xs sm:text-sm leading-relaxed">
                        <div><strong>① 這是什麼：</strong>{notif.five_questions.what_is_it}</div>
                        <div><strong>② 要不要辦／期限：</strong>{notif.five_questions.need_action_and_deadline}</div>
                        <div><strong>③ 去哪裡／帶什麼：</strong>{notif.five_questions.where_and_what_to_bring}</div>
                        <div><strong>④ 哪裡要簽名：</strong>{notif.five_questions.where_to_sign}</div>
                        <div><strong>⑤ 注意事項：</strong>{notif.five_questions.important_notes}</div>
                      </div>
                    </details>
                  )}

                  {notif.suspicious_demands?.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {notif.suspicious_demands.map((d, idx) => (
                        <span
                          key={idx}
                          className="rounded-lg bg-rose-100 px-2.5 py-1 text-xs font-bold text-rose-800 border border-rose-200"
                        >
                          ! 可疑要求：{d}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-3">
                    <div className="text-xs text-slate-500">
                      推播管道：LINE 官方帳號（銀齡家屬守護網）
                    </div>

                    {/* 真實 LINE 行動按鈕組 */}
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          handleOpenNativeLineShare(
                            notif.line_share_text ||
                              `【銀齡金融翻譯官】${notif.doc_title}：${notif.summary}`
                          )
                        }
                        className="inline-flex items-center gap-1.5 rounded-xl bg-[#06C755] px-3.5 py-1.5 text-xs font-bold text-white shadow-sm hover:bg-[#05b04b] transition"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        💬 開啟 LINE 轉傳給家屬／群組
                      </button>

                      <button
                        type="button"
                        disabled={pushingNotifId === notif.id}
                        onClick={() => handlePushNotifToLineBot(notif)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-[#06C755] bg-white px-3 py-1.5 text-xs font-bold text-[#05943f] hover:bg-emerald-50 disabled:opacity-50 transition"
                      >
                        <Send className="h-3.5 w-3.5" />
                        {pushingNotifId === notif.id ? '推播中...' : '📲 LINE Bot 即時推播'}
                      </button>

                      <button
                        type="button"
                        onClick={() =>
                          handleCopyLineText(
                            notif.id,
                            notif.line_share_text ||
                              `【銀齡金融翻譯官】${notif.doc_title}：${notif.summary}`
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100"
                      >
                        {copiedNotifId === notif.id ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-emerald-600" />
                            已複製
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" />
                            複製 LINE 訊息
                          </>
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Real LINE Family Reply Display */}
                  {notif.family_reply && (
                    <div className="mt-4 rounded-xl bg-emerald-50 p-4 border border-emerald-200">
                      <div className="flex items-center gap-2 text-sm font-bold text-emerald-900">
                        <MessageSquareHeart className="h-4 w-4 text-emerald-700" />
                        {notif.family_reply.sender} 已透過 LINE 回覆長輩（{notif.family_reply.time}）：
                      </div>
                      <p className="mt-1 text-base font-semibold text-emerald-950">
                        「{notif.family_reply.message}」
                      </p>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
