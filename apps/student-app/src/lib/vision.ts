import { Platform } from "react-native";
import * as ImagePicker from "expo-image-picker";
import { ApiError, request } from "./api";
import type { NoteInput } from "./notes";

// Gemini chỉ làm "mắt": giải thích hình hoặc chép chữ. Sửa bài và trắc nghiệm do Gia sư đã huấn luyện (Qwen) làm.
export type VisionMode = "explain" | "transcribe" | "transcribe_work";
export type ImageTask = "explain" | "transcribe" | "correct" | "quiz";
export type VisionReply = {
  mode: VisionMode; answer: string; model: string; truncated: boolean;
  problem?: string | null; attempt?: string | null;
};
export type AiStatus = { tutor: boolean; vision: boolean };
export type ImageAsset = Pick<ImagePicker.ImagePickerAsset, "uri" | "fileName" | "mimeType" | "fileSize" | "file" | "width" | "height">;

export const imageTasks: { task: ImageTask; label: string; help: string; action: string; field: string; tutor: boolean }[] = [
  { task: "explain", label: "Giải thích hình", action: "Giải thích ảnh", tutor: false,
    help: "Gemini giải thích biểu đồ, sơ đồ, hình vẽ, bảng hoặc tóm tắt trang chữ trong ảnh.",
    field: "Bạn muốn hỏi gì về ảnh? (không bắt buộc)" },
  { task: "transcribe", label: "Chép chữ", action: "Chép lại chữ trong ảnh", tutor: false,
    help: "Gemini chép nguyên văn chữ và công thức. Lưu thành ghi chú để Gia sư AI dùng làm học liệu.",
    field: "Ghi chú cho việc chép (không bắt buộc)" },
  { task: "correct", label: "Sửa bài", action: "Đọc và chấm bài làm", tutor: true,
    help: "Gemini chỉ chép đề và bài làm viết tay, rồi Gia sư đã huấn luyện tự chấm và tìm bước sai đầu tiên.",
    field: "Ghi chú cho việc chép (không bắt buộc), ví dụ: chỉ chép câu 2" },
  { task: "quiz", label: "Tạo trắc nghiệm", action: "Chép ảnh và tạo trắc nghiệm", tutor: true,
    help: "Gemini chép trang sách, slide hoặc vở ghi thành ghi chú. Gia sư đã huấn luyện tạo câu hỏi bám đúng nội dung ghi chú đó, nên chỉ dùng ảnh tài liệu đúng. Bài làm cần chấm thì chọn Sửa bài.",
    field: "Chủ đề muốn tập trung (không bắt buộc)" },
];
export const VISION_IMAGE_LIMIT_MB = 7;
export const VISION_QUESTION_LIMIT = 2000;
export const VISION_TIMEOUT_MS = 90_000;
const imageMimeTypes = ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"];
const imageExtensions = /\.(jpe?g|png|webp|heic|heif)$/i;

/** /health cho biết Tutor nội bộ và đọc ảnh bằng Gemini có đang bật không. */
export async function fetchAiStatus(signal?: AbortSignal): Promise<AiStatus> {
  const health = await request<{ ai_enabled?: boolean; vision_enabled?: boolean }>("/health", null, { signal });
  return { tutor: health.ai_enabled === true, vision: health.vision_enabled === true };
}

export function validateImageAsset(asset: ImageAsset): string | null {
  const size = asset.fileSize ?? asset.file?.size;
  if (size === 0) return "Ảnh đang trống. Hãy chọn ảnh khác.";
  if (size !== undefined && size > VISION_IMAGE_LIMIT_MB * 1024 * 1024)
    return `Ảnh vượt quá ${VISION_IMAGE_LIMIT_MB} MB. Hãy chọn ảnh nhỏ hơn hoặc chụp lại.`;
  const type = (asset.mimeType ?? asset.file?.type ?? "").toLowerCase();
  const name = asset.fileName ?? asset.file?.name ?? "";
  if (type ? !imageMimeTypes.includes(type) : name && !imageExtensions.test(name))
    return "Chỉ nhận ảnh JPG, PNG, WebP hoặc HEIC.";
  return null;
}

const notImageMessage = "Tệp này không phải ảnh thật (có thể chỉ bị đổi đuôi). Hãy chọn ảnh JPG, PNG, WebP hoặc HEIC.";

/** Ảnh thật bắt đầu bằng chữ ký JPEG, PNG, WebP hoặc HEIC/HEIF (giống kiểm tra phía API). */
export function looksLikeImage(head: Uint8Array): boolean {
  const at = (offset: number, text: string) => Array.from(text).every((ch, i) => head[offset + i] === ch.charCodeAt(0));
  if (head[0] === 0xff && head[1] === 0xd8 && head[2] === 0xff) return true;
  if (head[0] === 0x89 && at(1, "PNG")) return true;
  if (at(0, "RIFF") && at(8, "WEBP")) return true;
  return at(4, "ftyp") && ["heic", "heix", "hevc", "heim", "heis", "mif1", "msf1"].some((brand) => at(8, brand));
}

/** Trên web đọc vài byte đầu để chặn tệp đổi đuôi trước khi gửi. Native: ảnh đến từ thư viện ảnh/camera nên bỏ qua. */
export async function checkImageContent(asset: ImageAsset): Promise<string | null> {
  if (Platform.OS !== "web") return null;
  try {
    const blob = asset.file ?? await (await fetch(asset.uri)).blob();
    const head = new Uint8Array(await blob.slice(0, 16).arrayBuffer());
    return looksLikeImage(head) ? null : notImageMessage;
  } catch {
    return null; // Không đọc được thì để API kiểm tra.
  }
}

export type PickResult = { kind: "picked"; asset: ImageAsset } | { kind: "canceled" } | { kind: "denied" };

/** Mở thư viện ảnh hoặc camera. Ảnh được nén JPEG để nhẹ hơn khi gửi lên Gemini. */
export async function pickImage(source: "library" | "camera"): Promise<PickResult> {
  const options: ImagePicker.ImagePickerOptions = { mediaTypes: ["images"], quality: 0.8, exif: false, allowsEditing: false };
  if (source === "camera") {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (!permission.granted) return { kind: "denied" };
  }
  const result = source === "camera"
    ? await ImagePicker.launchCameraAsync(options)
    : await ImagePicker.launchImageLibraryAsync(options);
  if (result.canceled || !result.assets?.length) return { kind: "canceled" };
  return { kind: "picked", asset: result.assets[0] };
}

function imageName(asset: ImageAsset): string {
  const name = asset.fileName ?? asset.file?.name;
  if (name && imageExtensions.test(name)) return name;
  const type = asset.mimeType ?? asset.file?.type ?? "image/jpeg";
  return `anh.${type.split("/")[1]?.replace("jpeg", "jpg") || "jpg"}`;
}

async function imagePart(asset: ImageAsset): Promise<Blob> {
  if (Platform.OS === "web") {
    if (asset.file) return asset.file;
    return await (await fetch(asset.uri)).blob();
  }
  const { File } = await import("expo-file-system");
  const file = new File(asset.uri);
  // Giống uploadFile: fetch của Expo đọc bytes() từ đối tượng này.
  return {
    name: imageName(asset),
    type: asset.mimeType ?? (file.type || "image/jpeg"),
    bytes: () => file.bytes(),
  } as unknown as Blob;
}

async function imageForm(asset: ImageAsset, fields: Record<string, string | undefined>): Promise<FormData> {
  const form = new FormData();
  const part = await imagePart(asset);
  // Trên native, tên tệp đã nằm trong đối tượng part (giống uploadFile).
  if (Platform.OS === "web") form.append("file", part, imageName(asset));
  else form.append("file", part);
  for (const [key, value] of Object.entries(fields)) if (value) form.append(key, value);
  return form;
}

function checkedText(value: string | undefined, label: string): string {
  const text = value?.trim() ?? "";
  if (text.length > VISION_QUESTION_LIMIT) throw new Error(`${label} tối đa ${VISION_QUESTION_LIMIT} ký tự.`);
  return text;
}

export async function explainImage(
  token: string,
  asset: ImageAsset,
  input: { mode: VisionMode; question?: string; courseId?: string },
  signal?: AbortSignal,
  timeoutMs = VISION_TIMEOUT_MS,
): Promise<VisionReply> {
  const question = checkedText(input.question, "Câu hỏi");
  const form = await imageForm(asset, { mode: input.mode, question, course_id: input.courseId });
  return postImage<VisionReply>("/tutor/image", token, form, signal, timeoutMs);
}

/** Kết quả đọc ảnh thành ghi chú: vào danh sách Ghi chú và trở thành học liệu cho Gia sư AI. */
export function imageNoteInput(reply: VisionReply, input: { question?: string; courseId?: string; date?: Date }): NoteInput {
  const kind = reply.mode === "explain" ? "Giải thích ảnh" : reply.mode === "transcribe_work" ? "Bài làm từ ảnh" : "Chép từ ảnh";
  const date = (input.date ?? new Date()).toLocaleDateString("vi-VN");
  const topic = Array.from(input.question?.trim().replace(/\s+/g, " ") ?? "").slice(0, 100).join("");
  // Nguồn ghi ở tiêu đề, không chèn vào nội dung, để Gia sư không lấy dòng chú thích làm học liệu.
  const title = `${kind} (Gemini)${topic ? `: ${topic}` : ` · ${date}`}`;
  return { title, content: reply.answer.trim(), course_id: input.courseId ?? null };
}

async function postImage<T>(endpoint: string, token: string, form: FormData, signal: AbortSignal | undefined, timeoutMs: number): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
  const forward = () => controller.abort();
  if (signal?.aborted) controller.abort();
  else signal?.addEventListener("abort", forward);
  try {
    return await request<T>(endpoint, token, { method: "POST", body: form, signal: controller.signal });
  } catch (error) {
    if (timedOut) {
      const timeout = new Error("Gemini phản hồi quá lâu.");
      timeout.name = "TimeoutError";
      throw timeout;
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", forward);
  }
}

export function visionErrorMessage(error: unknown): string {
  const name = typeof error === "object" && error !== null ? (error as { name?: unknown }).name : undefined;
  if (name === "AbortError") return "Đã hủy gửi ảnh.";
  if (name === "TimeoutError") return "Gemini phản hồi quá lâu. Hãy thử lại hoặc dùng ảnh nhỏ hơn.";
  if (error instanceof ApiError) {
    if (error.status === 401) return "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.";
    if (error.status === 404) return "Đọc ảnh chưa được bật trên máy chủ.";
    // 413, 415, 422, 429, 503: API đã trả lời nhắn tiếng Việt cụ thể.
    return error.message;
  }
  return error instanceof Error ? error.message : "Không gửi được ảnh lúc này. Vui lòng thử lại.";
}
