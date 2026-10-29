import { createElement, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, Modal, Platform, Text, View } from "react-native";
import * as DocumentPicker from "expo-document-picker";
import { Action, Card, Label, Pill } from "./ui";
import { C } from "../theme/tokens";
import { sampleDocs } from "../data/demo";
import { useAuth } from "../lib/auth";
import { ApiError, uploadFile, type Document } from "../lib/api";
import {
  documentApi,
  documentErrorMessage,
  documentTypes,
  openNativeDocument,
  saveDocumentBlob,
  validateDocumentAsset,
} from "../lib/documents";

type Preview = { id: string; name: string; url: string };

const processingLabels: Record<Document["processing_status"], string> = {
  pending: "Đang xử lý nội dung",
  unprocessed: "Chưa xử lý nội dung",
  ready: "Đã sẵn sàng cho tìm kiếm",
  empty: "Không tìm thấy văn bản",
  failed: "Xử lý nội dung thất bại",
  unsupported: "Chưa hỗ trợ trích xuất định dạng này",
};
const indexingLabels: Record<Document["indexing_status"], string> = {
  pending: "AI: chờ lập chỉ mục",
  processing: "AI: đang tạo embedding",
  ready: "AI: sẵn sàng hỏi đáp",
  failed: "AI: lập chỉ mục thất bại",
};

export function DocumentPanel({ courseId, disabled = false }: { courseId?: string; disabled?: boolean }) {
  const { token, demo } = useAuth();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [loading, setLoading] = useState(!demo);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [selected, setSelected] = useState<DocumentPicker.DocumentPickerAsset | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Document | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const operation = useRef<string | null>(null);
  const pendingLoad = useRef<AbortController | null>(null);
  const pendingFile = useRef<AbortController | null>(null);
  const downloads = useRef<(() => void)[]>([]);
  const mounted = useRef(true);
  const scope = useMemo(() => ({ token, courseId, demo }), [token, courseId, demo]);
  const currentScope = useRef(scope);
  currentScope.current = scope;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      pendingLoad.current?.abort();
      pendingFile.current?.abort();
      downloads.current.forEach((cleanup) => cleanup());
    };
  }, []);

  useEffect(() => {
    pendingFile.current?.abort();
    downloads.current.forEach((cleanup) => cleanup());
    downloads.current = [];
    setDocuments([]);
    setSelected(null);
    setPendingDelete(null);
    setPreview(null);
    setLoadError("");
    setActionError("");
    setNotice("");
    setBusy(null);
    operation.current = null;
  }, [token, courseId, demo]);

  useEffect(() => {
    return () => { if (preview) URL.revokeObjectURL(preview.url); };
  }, [preview]);

  const refresh = useCallback(() => {
    pendingLoad.current?.abort();
    if (demo || !token) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    pendingLoad.current = controller;
    setLoading(true);
    setLoadError("");
    documentApi.list(token, courseId, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setDocuments(data); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(documentErrorMessage(err));
        if (err instanceof ApiError && [401, 403, 404].includes(err.status)) setDocuments([]);
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
  }, [token, courseId, demo]);

  useFocusEffect(useCallback(() => {
    refresh();
    return () => {
      pendingLoad.current?.abort();
      pendingFile.current?.abort();
    };
  }, [refresh]));

  function isCurrent() {
    return mounted.current && currentScope.current === scope;
  }

  function begin(name: string) {
    if (disabled || operation.current) return false;
    operation.current = name;
    setBusy(name);
    setActionError("");
    setNotice("");
    return true;
  }

  function finish() {
    if (isCurrent()) {
      operation.current = null;
      setBusy(null);
    }
  }

  async function pick() {
    if (!begin("pick")) return;
    try {
      // Android grants access to the content URI; Expo Go's picker cache is outside the file scope.
      const result = await DocumentPicker.getDocumentAsync({ type: documentTypes, copyToCacheDirectory: Platform.OS !== "android" });
      if (result.canceled || !isCurrent()) return;
      const asset = result.assets[0];
      const invalid = validateDocumentAsset(asset);
      if (invalid) {
        setActionError(invalid);
        return;
      }
      setSelected(asset);
    } catch (err) {
      if (isCurrent()) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  async function upload() {
    if (!token || !selected || !begin("upload")) return;
    try {
      const created = await uploadFile(token, selected, courseId);
      if (!isCurrent()) return;
      setDocuments((old) => [created, ...old.filter((doc) => doc.id !== created.id)]);
      setSelected(null);
      setNotice("Đã tải lên tài liệu.");
      refresh();
    } catch (err) {
      if (isCurrent()) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  async function open(document: Document, download = false) {
    if (!token || !begin(`file:${document.id}`)) return;
    const controller = new AbortController();
    pendingFile.current = controller;
    try {
      if (Platform.OS !== "web") {
        await openNativeDocument(document, token, controller.signal);
        if (isCurrent() && !controller.signal.aborted) setNotice("Tệp đã sẵn sàng để mở hoặc lưu qua ứng dụng phù hợp.");
        return;
      }
      const blob = await documentApi.download(document.id, token, controller.signal);
      if (!isCurrent() || controller.signal.aborted) return;
      if (download || document.media_type !== "application/pdf") {
        downloads.current.push(saveDocumentBlob(blob, document.original_name));
        setNotice("Đã gửi tệp tới trình tải xuống của trình duyệt.");
      } else {
        setPreview({ id: document.id, name: document.original_name, url: URL.createObjectURL(blob) });
      }
    } catch (err) {
      if (isCurrent() && !controller.signal.aborted) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  async function remove() {
    if (!token || !pendingDelete || !begin("delete")) return;
    const target = pendingDelete;
    try {
      await documentApi.remove(target.id, token);
      if (!isCurrent()) return;
      setDocuments((old) => old.filter((doc) => doc.id !== target.id));
      if (preview?.id === target.id) setPreview(null);
      setPendingDelete(null);
      setNotice("Đã xóa tài liệu.");
      refresh();
    } catch (err) {
      if (isCurrent()) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  async function indexDocument(document: Document) {
    if (!token || !begin(`index:${document.id}`)) return;
    try {
      const queued = await documentApi.index(document.id, token, document.indexing_status !== "pending");
      if (!isCurrent()) return;
      setDocuments((old) => old.map((item) => item.id === queued.id ? queued : item));
      setNotice("Đã gửi yêu cầu lập chỉ mục. Hãy tải lại danh sách để xem trạng thái mới.");
    } catch (err) {
      if (isCurrent()) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  const locked = disabled || busy !== null;
  const visible = demo ? (courseId ? [] : sampleDocs) : documents;

  return (
    <View style={{ gap: 12, marginTop: 20 }}>
      <Label>{courseId ? "Tài liệu của môn học" : "Tài liệu của tôi"}</Label>
      {demo ? (
        <Pill tint={C.softYellow}>Tài liệu minh họa · Đăng nhập để quản lý tài liệu thật</Pill>
      ) : (
        <>
          <Text style={{ color: C.muted, lineHeight: 20 }}>
            {courseId
              ? "Tài liệu tải lên tại đây sẽ được gắn với môn học đang mở."
              : "Để gắn tài liệu với môn học, hãy tải lên tại trang chi tiết môn học. Tải lên tại đây sẽ lưu vào thư viện chung."}
          </Text>
          <Action title={busy === "pick" ? "Đang chọn tệp..." : "+ Chọn PDF / DOCX / PPTX"} onPress={pick} disabled={locked || loading} />
          {selected && (
            <Card style={{ gap: 10 }}>
              <Text style={{ color: C.ink, fontWeight: "700" }}>{selected.name}</Text>
              <Text style={{ color: C.muted }}>Chỉ hỗ trợ PDF, DOCX và PPTX. Tệp sẽ được kiểm tra trước khi lưu.</Text>
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
                <Action title={busy === "upload" ? "Đang tải lên..." : "Tải lên tài liệu"} onPress={upload} disabled={locked} />
                <Action title="Bỏ chọn" onPress={() => setSelected(null)} secondary disabled={locked} />
              </View>
            </Card>
          )}
        </>
      )}
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.indigo }}>{notice}</Text>}
      {!!actionError && !pendingDelete && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
      {loading && !demo && (
        <View style={{ gap: 8 }}>
          <ActivityIndicator color={C.indigo} />
          <Text style={{ color: C.muted }}>Đang tải danh sách tài liệu...</Text>
        </View>
      )}
      {!!loadError && !demo && (
        <Card style={{ gap: 10 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text>
          <Action title="Thử tải lại tài liệu" onPress={refresh} secondary disabled={locked || loading} />
        </Card>
      )}
      {!demo && !loading && !loadError && !documents.length && (
        <Card><Text style={{ color: C.muted }}>Chưa có tài liệu{courseId ? " trong môn học này" : " nào"}. Hãy chọn tệp đầu tiên của bạn.</Text></Card>
      )}
      {preview && Platform.OS === "web" && (
        <Card style={{ gap: 12 }}>
          <Label>{preview.name}</Label>
          <Text style={{ color: C.muted }}>Nếu trình duyệt không hiển thị PDF, hãy chọn Tải xuống ở tài liệu bên dưới.</Text>
          <Action title="Đóng PDF" onPress={() => setPreview(null)} secondary />
          {createElement("iframe", { src: preview.url, title: preview.name, style: { width: "100%", height: 500, border: 0 } })}
        </Card>
      )}
      {visible.map((doc) => (
        <Card key={doc.id} style={{ gap: 12 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <View style={{ backgroundColor: doc.media_type === "application/pdf" ? C.softPeach : C.lavender, borderRadius: 12, padding: 12 }}>
              <Text style={{ color: C.indigo, fontWeight: "800" }}>{doc.original_name.split(".").pop()?.toUpperCase()}</Text>
            </View>
            <View style={{ flex: 1, gap: 5 }}>
              <Text style={{ color: C.ink, fontWeight: "800" }}>{doc.original_name}</Text>
              <Text style={{ color: C.muted, fontSize: 12 }}>{(doc.size_bytes / 1024 / 1024).toFixed(2)} MB</Text>
              <Text style={{ color: C.muted, fontSize: 12 }}>
                {processingLabels[doc.processing_status] ?? "Chưa rõ trạng thái xử lý"}
              </Text>
              {!!doc.processing_error && <Text style={{ color: C.muted, fontSize: 12 }}>{doc.processing_error}</Text>}
              <Text style={{ color: C.muted, fontSize: 12 }}>{indexingLabels[doc.indexing_status] ?? "AI: chưa rõ trạng thái"}</Text>
              {!!doc.indexing_error && <Text style={{ color: C.muted, fontSize: 12 }}>{doc.indexing_error}</Text>}
            </View>
          </View>
          {!demo && (
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              {(Platform.OS !== "web" || doc.media_type === "application/pdf") && (
                <Action title={busy === `file:${doc.id}` ? "Đang tải tệp..." : Platform.OS === "web" ? "Xem PDF" : "Mở / Lưu tệp"} onPress={() => open(doc)} disabled={locked} />
              )}
              {Platform.OS === "web" && <Action title="Tải xuống" onPress={() => open(doc, true)} secondary disabled={locked} />}
              {doc.processing_status === "ready" && (
                <Action title={doc.indexing_status === "processing" ? "Khôi phục nếu bị kẹt" : doc.indexing_status === "ready" ? "Lập chỉ mục lại" : "Lập chỉ mục AI"} onPress={() => indexDocument(doc)} secondary disabled={locked} />
              )}
              <Action title="Xóa tài liệu" onPress={() => { setPendingDelete(doc); setActionError(""); }} secondary disabled={locked} />
            </View>
          )}
        </Card>
      ))}
      <Modal visible={pendingDelete !== null} transparent animationType="fade" onRequestClose={() => { if (!operation.current) setPendingDelete(null); }}>
        <View style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 20 }}>
          <Card style={{ width: "100%", maxWidth: 480, gap: 14 }}>
            <Label>Xác nhận xóa tài liệu?</Label>
            <Text style={{ color: C.ink, fontWeight: "700" }}>{pendingDelete?.original_name}</Text>
            <Text style={{ color: C.ink, lineHeight: 22 }}>Tài liệu và tệp lưu trên máy chủ sẽ bị xóa vĩnh viễn. Môn học và ghi chú vẫn được giữ nguyên.</Text>
            {!!actionError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={busy === "delete" ? "Đang xóa..." : "Xác nhận xóa"} onPress={remove} disabled={locked} />
              <Action title="Hủy xóa" onPress={() => setPendingDelete(null)} secondary disabled={locked} />
            </View>
          </Card>
        </View>
      </Modal>
    </View>
  );
}
