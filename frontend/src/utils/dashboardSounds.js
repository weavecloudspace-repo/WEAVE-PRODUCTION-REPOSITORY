export const DASHBOARD_SOUND_KEY = "weave:dashboard-sounds";

const cues = {
  notice: [[784, 0, 0.12, 0.028]],
  job: [[523.25, 0, 0.17, 0.047], [783.99, 0.10, 0.22, 0.039]],
  attention: [[523.25, 0, 0.16, 0.037], [440, 0.10, 0.20, 0.031]],
};

export function dashboardSoundsEnabled(browser = window) {
  if (enabledOverride !== undefined) return enabledOverride;
  try {
    return browser.localStorage.getItem(DASHBOARD_SOUND_KEY) !== "off";
  } catch {
    return true;
  }
}

let context;
let enabledOverride;
let lastPlayed = -Infinity;

export function setDashboardSoundsEnabled(enabled) {
  try {
    window.localStorage.setItem(DASHBOARD_SOUND_KEY, enabled ? "on" : "off");
    enabledOverride = undefined;
  } catch {
    // Keep the in-page preference when storage is unavailable.
    enabledOverride = enabled;
  }
}

export function unlockDashboardSounds(event) {
  if (!event.isTrusted || !dashboardSoundsEnabled()) return;
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!Audio) return;
  try {
    context ||= new Audio();
    if (context.state !== "running") context.resume().catch(() => {});
  } catch {
    // Autoplay and unavailable audio devices must not affect the dashboard.
  }
}

export function playDashboardSound(cue) {
  const notes = cues[cue];
  if (!notes || !dashboardSoundsEnabled() ||
      document.visibilityState !== "visible" || !document.hasFocus() ||
      context?.state !== "running") return false;
  const now = context.currentTime;
  if (cue === "notice" && now - lastPlayed < 0.45) return false;
  try {
    for (const [pitch, delay, duration, volume] of notes) {
      const start = now + delay;
      const oscillator = context.createOscillator();
      const envelope = context.createGain();
      oscillator.type = "sine";
      oscillator.frequency.value = pitch;
      envelope.gain.setValueAtTime(0.0001, start);
      envelope.gain.exponentialRampToValueAtTime(volume, start + 0.025);
      envelope.gain.exponentialRampToValueAtTime(0.0001, start + duration);
      oscillator.connect(envelope);
      envelope.connect(context.destination);
      oscillator.onended = () => {
        oscillator.disconnect();
        envelope.disconnect();
      };
      oscillator.start(start);
      oscillator.stop(start + duration);
    }
    lastPlayed = now;
    return true;
  } catch {
    return false;
  }
}

// Imports create an inbox delivery as well as a Jobs outcome. When Jobs
// handles imports, give that completion a single cue, not two.
export function shouldSoundForNotification(message, importsHandled, seen) {
  const id = message?.data?.notification_id;
  if (message?.type !== "notification.created" || !id || seen.has(id)) return false;
  seen.add(id);
  if (seen.size > 128) seen.delete(seen.values().next().value);
  return !importsHandled || message.data.source_type !== "bulk_import";
}
