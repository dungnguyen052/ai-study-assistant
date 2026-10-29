export const sampleCourses = [
  { id: 'demo-math', title: 'Toán học', subject: 'Khoa học tự nhiên', color: '#DCE6FF', icon: '∑', progress: 75, detail: '12 tài liệu · 4 ghi chú' },
  { id: 'demo-physics', title: 'Vật lý', subject: 'Khoa học tự nhiên', color: '#FFE5DB', icon: '⚛', progress: 40, detail: '8 tài liệu · 2 ghi chú' },
  { id: 'demo-chem', title: 'Hóa học', subject: 'Khoa học tự nhiên', color: '#D8F1E7', icon: '⚗', progress: 20, detail: '6 tài liệu' },
  { id: 'demo-lit', title: 'Ngữ văn', subject: 'Khoa học xã hội', color: '#FFF0C8', icon: '✎', progress: 60, detail: '5 tài liệu' },
  { id: 'demo-english', title: 'Tiếng Anh', subject: 'Ngoại ngữ', color: '#E7E3FF', icon: 'Aa', progress: 35, detail: '10 tài liệu' },
];
export const sampleNotes = [
  { id: 'demo-note-1', title: 'Hàm số bậc hai', content: 'Ghi nhớ: y = ax² + bx + c, với a ≠ 0.', color: '#E5ECFF' },
  { id: 'demo-note-2', title: 'Dao động điều hòa', content: 'Chu kỳ, tần số và biên độ dao động.', color: '#FFF0D9' },
  { id: 'demo-note-3', title: 'Từ vựng IELTS', content: 'ambition · evidence · consistent', color: '#E2F6EC' },
  { id: 'demo-note-4', title: 'Lỗi thường gặp Python', content: 'Chú ý indentation và giới hạn vòng lặp.', color: '#F5E7FF' },
];
export const sampleDocs = [
  { id: 'demo-1', original_name: 'Tổng hợp công thức Toán 12.pdf', media_type: 'application/pdf', size_bytes: 2530000, course_id: null, processing_status: 'ready' as const, processing_error: null, indexing_status: 'ready' as const, indexing_error: null, embedding_model: 'demo', embedding_dimensions: 768, uploaded_at: '' },
  { id: 'demo-2', original_name: 'Bài giảng Hàm số bậc hai.pptx', media_type: 'application/vnd.openxmlformats-officedocument.presentationml.presentation', size_bytes: 1270000, course_id: null, processing_status: 'unsupported' as const, processing_error: 'Định dạng này chưa hỗ trợ trích xuất nội dung.', indexing_status: 'failed' as const, indexing_error: 'Nội dung chưa sẵn sàng.', embedding_model: null, embedding_dimensions: null, uploaded_at: '' },
  { id: 'demo-3', original_name: 'Đề cương ôn tập.docx', media_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', size_bytes: 164000, course_id: null, processing_status: 'ready' as const, processing_error: null, indexing_status: 'ready' as const, indexing_error: null, embedding_model: 'demo', embedding_dimensions: 768, uploaded_at: '' },
];
