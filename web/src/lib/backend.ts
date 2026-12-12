import { execFile, spawn } from "child_process";
import path from "path";
import { promisify } from "util";

const execFileAsync = promisify(execFile);

export const PROJECT_ROOT = path.resolve(process.cwd(), "..");
export const DATA_DIR = process.env.LOCAL_DATA_DIR
  ? path.resolve(PROJECT_ROOT, process.env.LOCAL_DATA_DIR)
  : path.join(PROJECT_ROOT, "data");
export const UPLOADS_DIR = path.join(DATA_DIR, "uploads");
export const PYTHON_BIN = process.env.PYTHON_BIN || "python3";

export interface MeetingRecord {
  id: string;
  title: string;
  audio_filename: string;
  storage_path: string;
  audio_sha256: string;
  duration_sec: number | null;
  original_offset_sec: number;
  status: "queued" | "transcribing" | "extracting" | "ready" | "failed";
  detected_language: string | null;
  error_message: string | null;
  attempt_count: number;
  created_at: string;
  updated_at: string;
}

export interface TranscriptSegment {
  id: string;
  meeting_id: string;
  seq_index: number;
  speaker: string;
  start_sec: number;
  end_sec: number;
  text: string;
}

export interface SummaryBullet {
  id: string;
  text: string;
  supporting_segment_ids: string[];
  start_sec: number;
  end_sec: number;
}

export interface DecisionItem {
  id: string;
  statement: string;
  quote: string;
  supporting_segment_ids: string[];
  start_sec: number;
  end_sec: number;
}

export interface ActionItem {
  id: string;
  task: string;
  assignee: string | null;
  deadline: string | null;
  quote: string;
  supporting_segment_ids: string[];
  start_sec: number;
  end_sec: number;
  review_status: "unreviewed" | "confirmed" | "dismissed";
}

export interface MeetingBundle {
  meeting: MeetingRecord;
  segments: TranscriptSegment[];
  summary_bullets: SummaryBullet[];
  decisions: DecisionItem[];
  action_items: ActionItem[];
}

// Web uploads and retries never opt in to the CLI's optional remote extractor.
function localWorkerEnv() {
  const env: NodeJS.ProcessEnv = { ...process.env, LOCAL_DATA_DIR: DATA_DIR, EXTRACTOR_MODE: "local" };
  delete env.OPENAI_API_KEY;
  return env;
}

export async function runBridge<T>(args: string[]): Promise<T> {
  const bridgeScript = path.join(PROJECT_ROOT, "worker", "api_bridge.py");
  const { stdout } = await execFileAsync(PYTHON_BIN, [bridgeScript, "--data-dir", DATA_DIR, ...args], {
    cwd: PROJECT_ROOT,
    env: localWorkerEnv(),
    maxBuffer: 10 * 1024 * 1024,
  });
  return JSON.parse(stdout) as T;
}

export function spawnBackgroundWorker(meeting: MeetingRecord): void {
  const child = spawn(
    PYTHON_BIN,
    [
      "-m", "worker.pipeline", "--meeting-id", meeting.id, "--data-dir", DATA_DIR,
      "--expected-attempt", String(meeting.attempt_count), "--extractor-mode", "local",
    ],
    {
      cwd: PROJECT_ROOT,
      env: localWorkerEnv(),
      detached: true,
      stdio: "ignore",
    }
  );
  child.unref();
}
