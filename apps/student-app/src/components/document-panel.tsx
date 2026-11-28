import { createElement, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, Modal, Platform, Text, View } from "react-native";
import * as DocumentPicker from "expo-document-picker";
import { CoursePicker } from "./course-picker";
import { Action, Card, Field, Label, Pill } from "./ui";
import { C } from "../theme/tokens";
import { sampleDocs } from "../data/demo";
import { useAuth } from "../lib/auth";
import { ApiError, uploadFile, type Course, type Document } from "../lib/api";
import { courseApi, courseErrorMessage } from "../lib/courses";
import {
  documentApi,
  documentErrorMessage,
  documentTypes,
  openNativeDocument,
  saveDocumentBlob,
  validateDocumentAsset,
} from "../lib/documents";
import { recordLearningOpen } from "../lib/learning";
import { loadWithTimeout } from "../lib/load";
import { normalizeSearchText } from "../lib/search";

type Preview = { id: string; name: string; url: string };

export function DocumentPanel({ courseId, disabled = false, openId, onOpenHandled }: {
  courseId?: string;
  disabled?: boolean;
  openId?: string;
  onOpenHandled?: () => void;
}) {
  const { token, demo } = useAuth();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<string>();
  const [courses, setCourses] = useState<Course[]>([]);
  const [coursesLoading, setCoursesLoading] = useState(false);
  const [coursesError, setCoursesError] = useState("");
  const [pickingCourse, setPickingCourse] = useState(false);
  const [loading, setLoading] = useState(!demo);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [failedOpen, setFailedOpen] = useState<{ document: Document; download: boolean } | null>(null);
  const [notice, setNotice] = useState("");
  const [selected, setSelected] = useState<DocumentPicker.DocumentPickerAsset | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Document | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const handledOpen = useRef<string | null>(null);
  const operation = useRef<string | null>(null);
  const pendingLoad = useRef<AbortController | null>(null);
  const pendingCourses = useRef<AbortController | null>(null);
  const pendingFile = useRef<AbortController | null>(null);
  const downloads = useRef<(() => void)[]>([]);
  const mounted = useRef(true);
  const scope = useMemo(() => ({ token, courseId, demo }), [token, courseId, demo]);
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const selectedCourse = courseId ?? filter;
  const filterName = courses.find((course) => course.id === filter)?.title ?? "Môn học đã chọn";

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      pendingLoad.current?.abort();
      pendingCourses.current?.abort();
      pendingFile.current?.abort();
      downloads.current.forEach((cleanup) => cleanup());
    };
  }, []);

  useEffect(() => {
    pendingFile.current?.abort();
    pendingCourses.current?.abort();
    downloads.current.forEach((cleanup) => cleanup());
    downloads.current = [];
    setDocuments([]);
    setCourses([]);
    setCoursesLoading(false);
    setCoursesError("");
    setPickingCourse(false);
    setFilter(undefined);
    setQuery("");
    setSelected(null);
    setPendingDelete(null);
    setPreview(null);
    setLoadError("");
    setActionError("");
    setHistoryError("");
    setFailedOpen(null);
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
    loadWithTimeout((signal) => documentApi.list(token, selectedCourse, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setDocuments(data); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(documentErrorMessage(err));
        if (err instanceof ApiError && [401, 403, 404].includes(err.status)) setDocuments([]);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          pendingLoad.current = null;
          setLoading(false);
        }
      });
  }, [token, selectedCourse, demo]);

  const refreshCourses = useCallback(() => {
    pendingCourses.current?.abort();
    if (!token || demo) return;

    const controller = new AbortController();
    pendingCourses.current = controller;
    setCoursesLoading(true);
    setCoursesError("");
    loadWithTimeout((signal) => courseApi.list(token, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setCourses(data); })
      .catch((err: unknown) => { if (!controller.signal.aborted) setCoursesError(courseErrorMessage(err)); })
      .finally(() => { if (!controller.signal.aborted) setCoursesLoading(false); });
  }, [token, demo]);

  useFocusEffect(useCallback(() => {
    refresh();
    return () => {
      pendingLoad.current?.abort();
      pendingFile.current?.abort();
    };
  }, [refresh]));

  const isCurrent = useCallback(() => {
    return mounted.current && currentScope.current === scope;
  }, [scope]);

  const begin = useCallback((name: string) => {
    if (disabled || operation.current) return false;
    operation.current = name;
    setBusy(name);
    setActionError("");
    setFailedOpen(null);
    setNotice("");
    return true;
  }, [disabled]);

  const finish = useCallback(() => {
    if (isCurrent()) {
      operation.current = null;
      setBusy(null);
    }
  }, [isCurrent]);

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
      const created = await uploadFile(token, selected, selectedCourse);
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

  const open = useCallback(async (document: Document, download = false) => {
    if (!token || !begin(`file:${document.id}`)) return;
    setHistoryError("");
    const controller = new AbortController();
    pendingFile.current = controller;
    try {
      if (Platform.OS !== "web") {
        await openNativeDocument(document, token, controller.signal);
        if (!isCurrent() || controller.signal.aborted) return;
        setNotice("Tệp đã sẵn sàng để mở hoặc lưu qua ứng dụng phù hợp.");
      } else {
        const blob = await loadWithTimeout((signal) => documentApi.download(document.id, token, signal), controller.signal);
        if (!isCurrent() || controller.signal.aborted) return;
        if (download || document.media_type !== "application/pdf") {
          downloads.current.push(saveDocumentBlob(blob, document.original_name));
          setNotice("Đã gửi tệp tới trình tải xuống của trình duyệt.");
        } else {
          setPreview({ id: document.id, name: document.original_name, url: URL.createObjectURL(blob) });
        }
        if (download && document.media_type === "application/pdf") return;
      }
      void recordLearningOpen("document", document.id, token).catch(() => {
        if (isCurrent()) setHistoryError("Chưa lưu được mục Tiếp tục học.");
      });
    } catch (err) {
      if (isCurrent() && !controller.signal.aborted) {
        setActionError(documentErrorMessage(err));
        if (!(err instanceof ApiError && [401, 403, 404].includes(err.status))) {
          setFailedOpen({ document, download });
        }
      }
    } finally {
      finish();
    }
  }, [token, begin, finish, isCurrent]);

  useFocusEffect(useCallback(() => {
    if (!openId) {
      handledOpen.current = null;
      return;
    }
    if (!token || demo || disabled || busy || loading || pendingLoad.current || loadError || handledOpen.current === openId) return;

    handledOpen.current = openId;
    onOpenHandled?.();
    const document = documents.find((item) => item.id === openId);
    if (document) void open(document);
    else setActionError("Tài liệu này không còn khả dụng.");
  }, [openId, onOpenHandled, token, demo, disabled, busy, loading, loadError, documents, open]));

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

  function chooseCourse(value: string) {
    const nextFilter = value === "all" ? undefined : value;
    setPickingCourse(false);
    if (nextFilter === filter) return;
    pendingLoad.current?.abort();
    setFilter(nextFilter);
    setDocuments([]);
    setLoadError("");
    setLoading(true);
    setActionError("");
    setFailedOpen(null);
    setPreview(null);
    setNotice("");
  }

  const locked = disabled || busy !== null;
  const items = demo ? (courseId ? [] : sampleDocs) : documents;
  const search = normalizeSearchText(query);
  const visible = search ? items.filter((doc) => normalizeSearchText(doc.original_name).includes(search)) : items;

  return (
    <View style={{ gap: 12, marginTop: 20 }}>
      <Label>{courseId ? "Tài liệu của môn học" : "Tài liệu của tôi"}</Label>
      {demo ? (
        <Pill tint={C.softYellow}>Tài liệu minh họa · Đăng nhập để quản lý tài liệu thật</Pill>
      ) : (
        <>
          {!courseId && <Action title={`Bộ lọc: ${filter ? filterName : "Tất cả tài liệu"}`} onPress={() => { setPickingCourse(true); refreshCourses(); }} secondary disabled={locked} />}
          <Text style={{ color: C.muted, lineHeight: 20 }}>
            {selectedCourse ? "Tệp tải lên sẽ được gắn với môn học này." : "Tệp tải lên sẽ được lưu vào thư viện chung."}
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
      <Field placeholder="Tìm tài liệu theo tên tệp" value={query} onChangeText={setQuery} />
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.indigo }}>{notice}</Text>}
      {!!historyError && <Text accessibilityLiveRegion="polite" style={{ color: C.danger }}>{historyError}</Text>}
      {!!actionError && !pendingDelete && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
      {!!actionError && failedOpen && !pendingDelete && <Action title="Thử tải lại tệp" onPress={() => void open(failedOpen.document, failedOpen.download)} secondary disabled={locked} />}
      {busy?.startsWith("file:") && <Text accessibilityLiveRegion="polite" style={{ color: C.muted }}>Đang tải tệp...</Text>}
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
      {(!loading || demo) && !loadError && visible.length === 0 && (
        <Card><Text style={{ color: C.muted }}>{search ? "Không tìm thấy tài liệu phù hợp." : `Chưa có tài liệu${selectedCourse ? " trong môn học này" : " nào"}.`}</Text></Card>
      )}
      {preview && Platform.OS === "web" && (
        <Card style={{ gap: 12 }}>
          <Label>{preview.name}</Label>
          <Text style={{ color: C.muted }}>Nếu trình duyệt không hiển thị PDF, hãy chọn Tải xuống ở tài liệu bên dưới.</Text>
          <Action title="Đóng PDF" onPress={() => setPreview(null)} secondary />
          {createElement("iframe", { src: preview.url, title: preview.name, style: { width: "100%", height: 500, border: 0 } })}
        </Card>
      )}
      {(!loading || demo) && !loadError && visible.map((doc) => (
        <Card key={doc.id} style={{ gap: 12 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <View style={{ backgroundColor: doc.media_type === "application/pdf" ? C.softPeach : C.lavender, borderRadius: 12, padding: 12 }}>
              <Text style={{ color: C.indigo, fontWeight: "800" }}>{doc.original_name.split(".").pop()?.toUpperCase()}</Text>
            </View>
            <View style={{ flex: 1, gap: 5 }}>
              <Text style={{ color: C.ink, fontWeight: "800" }}>{doc.original_name}</Text>
              <Text style={{ color: C.muted, fontSize: 12 }}>{(doc.size_bytes / 1024 / 1024).toFixed(2)} MB</Text>
            </View>
          </View>
          {!demo && (
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              {(Platform.OS !== "web" || doc.media_type === "application/pdf") && (
                <Action title={busy === `file:${doc.id}` ? "Đang tải tệp..." : Platform.OS === "web" ? "Xem PDF" : "Mở / Lưu tệp"} onPress={() => open(doc)} disabled={locked} />
              )}
              {Platform.OS === "web" && <Action title="Tải xuống" onPress={() => open(doc, true)} secondary disabled={locked} />}
              <Action title="Xóa tài liệu" onPress={() => { setPendingDelete(doc); setActionError(""); }} secondary disabled={locked} />
            </View>
          )}
        </Card>
      ))}
      <CoursePicker
        visible={pickingCourse}
        title="Lọc tài liệu theo môn học"
        courses={courses}
        options={[{ id: "all", title: "Tất cả tài liệu" }]}
        loading={coursesLoading}
        error={coursesError}
        onRetry={refreshCourses}
        onSelect={chooseCourse}
        onClose={() => setPickingCourse(false)}
      />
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
