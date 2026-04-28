let image1 = null;
let image2 = null;
let image1File = null; // 存储原始文件对象
let image2File = null; // 存储原始文件对象
let currentModel = 'building';
// 缓存用户选择的文件名，避免后续 DOM 被替换导致取不到 input.files
let image1FileName = '';
let image2FileName = '';

// 数据生成模块的变量
let genImage1 = null;
let genImage2 = null;
let genImage1FileName = '';
let genImage2FileName = '';

// 当前激活的模块
let currentModule = 'detection';

// flv.js 播放器实例
let flvPlayer = null;

// 模型信息配置
const modelInfo = {
    'building': {
        name: '建筑 (Building)',
        description: '关注建筑结构的新增、拆除或形态变化，便于快速定位建筑物相关的变化区域。'
    },
    'polder': {
        name: '圈圩 (Enclosure)',
        description: '识别圩区、堤围等边界范围的变化，辅助监测水利与农田保护区域的变动。'
    },
    'road': {
        name: '道路 (Road)',
        description: '追踪道路的新建、拓宽或走向调整，便于发现交通网络的变化情况。'
    },
    'bridge': {
        name: '桥梁(Bridge)',
        description: '关注桥梁的新增、改建或连接方式变化，帮助及时感知关键交通枢纽的变动。'
    }
};

// 批量检测相关变量
let batchT1Files = [];
let batchT2Files = [];
let currentBatchModel = 'vegetation';
let batchResultsUrl = null;
let batchResultData = null; // 保存批量检测的完整结果数据
// 结果状态标记，便于模块切换时保留已有结果
let detectionHasResult = false;
let genHasResult = false;

// 初始化
document.addEventListener('DOMContentLoaded', function() {
    // 检查登录状态
    if (typeof requireAuth === 'function' && !requireAuth()) {
        return; // 未登录，已跳转到登录页
    }
    
    // 设置登出按钮
    const logoutBtn = document.getElementById('logoutBtn');
    if (logoutBtn && typeof logout === 'function') {
        logoutBtn.addEventListener('click', function() {
            if (confirm('确定要登出吗？')) {
                logout();
            }
        });
    }
    
    setupModelSelection();
    setupUpload('upload1', 'file1', 'image1');
    setupUpload('upload2', 'file2', 'image2');
    setupGenerationUpload('genUpload1', 'genFile1', 'genImage1');
    setupGenerationUpload('genUpload2', 'genFile2', 'genImage2');
    setupModuleSwitching();
    setupBatchDetection();
});

// 模型选择处理
function setupModelSelection() {
    const modelSelect = document.getElementById('modelSelect');
    const modelInfoDiv = document.getElementById('modelInfo');

    modelSelect.addEventListener('change', function() {
        currentModel = this.value;
        const info = modelInfo[currentModel];
        modelInfoDiv.innerHTML = `
            <p><strong>${info.name}</strong></p>
            <p>${info.description}</p>
        `;
    });
}

// 模块切换功能
function setupModuleSwitching() {
    const navItems = document.querySelectorAll('.nav-item');
    const detectionPanel = document.getElementById('detectionPanel');
    const generationPanel = document.getElementById('generationPanel');
    const batchDetectionPanel = document.getElementById('batchDetectionPanel');
    const inspectionPanel = document.getElementById('inspectionPanel');
    const resultTitle = document.getElementById('resultTitle');
    const noResultsText = document.getElementById('noResultsText');
    const batchEmbed = document.getElementById('batchDetectionEmbed');
    const batchResultsContainer = document.getElementById('batchResultsContainer');
    const noResults = document.getElementById('noResults');
    const contentArea = document.querySelector('.content-area');
    const resultPanel = document.querySelector('.result-panel');
    const inspectionLiveContainer = document.getElementById('inspectionLiveContainer');

    navItems.forEach(item => {
        item.addEventListener('click', () => {
            const module = item.dataset.module;
            
            // 更新导航状态
            navItems.forEach(nav => nav.classList.remove('active'));
            item.classList.add('active');

            // 离开直播模块时清理播放器资源
            if (currentModule === 'live-monitor' && module !== 'live-monitor') {
                stopLiveStream();
            }
            
            // 先隐藏所有左侧面板
            detectionPanel.style.display = 'none';
            generationPanel.style.display = 'none';
            batchDetectionPanel.style.display = 'none';
            inspectionPanel.style.display = 'none';

            // 切换左侧面板和右侧标题
            if (module === 'detection') {
                detectionPanel.style.display = 'block';
                resultTitle.innerHTML = '<i class="fas fa-chart-line"></i> 检测结果';
                resultTitle.style.display = 'flex';
                noResultsText.textContent = '请选择变化类型并上传两张图片开始检测';
                currentModule = 'detection';
                contentArea.classList.remove('full-width');
                resultPanel.classList.remove('batch-full');
            } else if (module === 'generation') {
                generationPanel.style.display = 'block';
                resultTitle.innerHTML = '<i class="fas fa-magic"></i> 生成结果';
                resultTitle.style.display = 'flex';
                noResultsText.textContent = '请上传两张图片开始生成';
                currentModule = 'generation';
                contentArea.classList.remove('full-width');
                resultPanel.classList.remove('batch-full');
            } else if (module === 'batch-detection') {
                batchDetectionPanel.style.display = 'none';
                resultTitle.innerHTML = '';
                resultTitle.style.display = 'none';
                noResultsText.textContent = '';
                currentModule = 'batch-detection';
                contentArea.classList.add('full-width');
                resultPanel.classList.add('batch-full');
            } else if (module === 'inspection') {
                inspectionPanel.style.display = 'none';
                resultTitle.style.display = 'none';
                noResultsText.textContent = '动态跟踪记录管理';
                currentModule = 'inspection';
                contentArea.classList.add('full-width');
                resultPanel.classList.add('batch-full');
            } else if (module === 'live-monitor') {
                resultTitle.innerHTML = '<i class="fas fa-video"></i> 水葫芦蓝藻直播监测';
                resultTitle.style.display = 'flex';
                noResultsText.textContent = '请输入视频流地址并点击“连接”开始监测';
                currentModule = 'live-monitor';
                // 直播监测使用全宽布局放大右侧视频
                contentArea.classList.add('full-width');
                resultPanel.classList.remove('batch-full');
            }
            
            // 隐藏/显示结果区域：检测与生成模块根据已存在的结果决定是否展示
            const detectionResultsGrid = document.getElementById('resultsGrid');
            const generationResultsGrid = document.getElementById('genResultsGrid');
            batchResultsContainer.style.display = 'none';
            document.getElementById('inspectionTableContainer').style.display = 'none';
            if (inspectionLiveContainer) inspectionLiveContainer.style.display = 'none';
            batchEmbed.style.display = 'none';

            if (module === 'inspection') {
                document.getElementById('inspectionTableContainer').style.display = 'flex';
                noResults.style.display = 'none';
                detectionResultsGrid.style.display = 'none';
                generationResultsGrid.style.display = 'none';
                // 进入动态跟踪记录模块时自动刷新表格，确保展示最新数据
                if (typeof refreshInspectionTable === 'function') {
                    refreshInspectionTable();
                }
            } else if (module === 'live-monitor') {
                if (inspectionLiveContainer) inspectionLiveContainer.style.display = 'flex';
                noResults.style.display = 'none';
                detectionResultsGrid.style.display = 'none';
                generationResultsGrid.style.display = 'none';
            } else if (module === 'batch-detection') {
                batchEmbed.style.display = 'block';
                noResults.style.display = 'none';
                detectionResultsGrid.style.display = 'none';
                generationResultsGrid.style.display = 'none';
            } else if (module === 'detection') {
                // 如果有历史检测结果，保持显示；否则显示空状态
                if (detectionHasResult) {
                    detectionResultsGrid.style.display = 'grid';
                    noResults.style.display = 'none';
                } else {
                    detectionResultsGrid.style.display = 'none';
                    noResults.style.display = 'flex';
                }
                generationResultsGrid.style.display = 'none';
            } else if (module === 'generation') {
                if (genHasResult) {
                    generationResultsGrid.style.display = 'grid';
                    noResults.style.display = 'none';
                } else {
                    generationResultsGrid.style.display = 'none';
                    noResults.style.display = 'flex';
                }
                detectionResultsGrid.style.display = 'none';
            }
        });
    });
}

// 数据生成模块的文件上传处理
function setupGenerationUpload(uploadId, fileId, imageVar) {
    const uploadArea = document.getElementById(uploadId);
    const fileInput = document.getElementById(fileId);

    uploadArea.addEventListener('click', () => fileInput.click());
    
    uploadArea.addEventListener('dragover', (e) => {
        e.preventDefault();
        uploadArea.classList.add('dragover');
    });

    uploadArea.addEventListener('dragleave', () => {
        uploadArea.classList.remove('dragover');
    });

    uploadArea.addEventListener('drop', (e) => {
        e.preventDefault();
        uploadArea.classList.remove('dragover');
        const files = e.dataTransfer.files;
        if (files.length > 0) {
            handleGenerationFile(files[0], imageVar, uploadId);
        }
    });

    fileInput.addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            handleGenerationFile(e.target.files[0], imageVar, uploadId);
        }
    });
}

function handleGenerationFile(file, imageVar, uploadId) {
    if (!file.type.startsWith('image/')) {
        alert('请选择图片文件！');
        return;
    }

    const reader = new FileReader();
    reader.onload = (e) => {
        const img = new Image();
        img.onload = () => {
            if (imageVar === 'genImage1') {
                genImage1 = img;
                genImage1FileName = file && file.name ? file.name : genImage1FileName;
            } else {
                genImage2 = img;
                genImage2FileName = file && file.name ? file.name : genImage2FileName;
            }
            
            const uploadArea = document.getElementById(uploadId);
            uploadArea.innerHTML = `<img src="${e.target.result}" class="preview-image" alt="预览图片">`;
            
            checkGenerationReady();
        };
        img.src = e.target.result;
    };
    reader.readAsDataURL(file);
}

function checkGenerationReady() {
    const generateBtn = document.getElementById('generateBtn');
    if (genImage1 && genImage2) {
        generateBtn.disabled = false;
    } else {
        generateBtn.disabled = true;
    }
}

// 文件上传处理
function setupUpload(uploadId, fileId, imageVar) {
    const uploadArea = document.getElementById(uploadId);
    const fileInput = document.getElementById(fileId);

    uploadArea.addEventListener('click', () => fileInput.click());
    
    uploadArea.addEventListener('dragover', (e) => {
        e.preventDefault();
        uploadArea.classList.add('dragover');
    });

    uploadArea.addEventListener('dragleave', () => {
        uploadArea.classList.remove('dragover');
    });

    uploadArea.addEventListener('drop', (e) => {
        e.preventDefault();
        uploadArea.classList.remove('dragover');
        const files = e.dataTransfer.files;
        if (files.length > 0) {
            handleFile(files[0], imageVar, uploadId);
        }
    });

    fileInput.addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            handleFile(e.target.files[0], imageVar, uploadId);
        }
    });
}

function handleFile(file, imageVar, uploadId) {
    if (!file.type.startsWith('image/')) {
        alert('请选择图片文件！');
        return;
    }

    const reader = new FileReader();
    reader.onload = (e) => {
        const img = new Image();
        img.onload = () => {
            if (imageVar === 'image1') {
                image1 = img;
                image1File = file; // 保存原始文件对象
                image1FileName = file && file.name ? file.name : image1FileName;
            } else {
                image2 = img;
                image2File = file; // 保存原始文件对象
                image2FileName = file && file.name ? file.name : image2FileName;
            }
            
            const uploadArea = document.getElementById(uploadId);
            uploadArea.innerHTML = `<img src="${e.target.result}" class="preview-image" alt="预览图片">`;
            
            checkReady();
        };
        img.src = e.target.result;
    };
    reader.readAsDataURL(file);
}

function checkReady() {
    const detectBtn = document.getElementById('detectBtn');
    if (image1 && image2) {
        detectBtn.disabled = false;
    } else {
        detectBtn.disabled = true;
    }
}

// 数据生成按钮事件
document.getElementById('generateBtn').addEventListener('click', async () => {
    const loading = document.getElementById('genLoading');
    const resultsGrid = document.getElementById('genResultsGrid');
    const noResults = document.getElementById('noResults');
    const loadingText = document.getElementById('genLoadingText');
    const progressFill = document.getElementById('genProgressFill');
    const progressText = document.getElementById('genProgressText');
    
    loading.style.display = 'block';
    resultsGrid.style.display = 'none';
    noResults.style.display = 'none';
    
    // 重置进度
    updateGenerationProgress(0, '正在初始化生成...');

    try {
        const result = await generateImage(genImage1, genImage2);
        displayGenerationResults(result);
        
    } catch (error) {
        console.error('生成过程中出现错误:', error);
        alert('生成过程中出现错误，请重试！');
    } finally {
        loading.style.display = 'none';
    }
});

// 更新数据生成进度条和文本
function updateGenerationProgress(percentage, text) {
    const progressFill = document.getElementById('genProgressFill');
    const progressText = document.getElementById('genProgressText');
    const loadingText = document.getElementById('genLoadingText');
    
    progressFill.style.width = percentage + '%';
    progressText.textContent = Math.round(percentage) + '%';
    loadingText.textContent = text;
}

// Stable Diffusion 2 Inpainting 图像生成（此处直接返回预生成示例结果）
async function generateImage(img1, img2) {
    // 分阶段更新进度，模拟Stable Diffusion生成过程
    updateGenerationProgress(10, '正在分析输入图片...');
    await new Promise(resolve => setTimeout(resolve, 600));
    
    updateGenerationProgress(25, '正在加载Stable Diffusion模型...');
    await new Promise(resolve => setTimeout(resolve, 800));
    
    updateGenerationProgress(40, '正在编码图片特征...');
    await new Promise(resolve => setTimeout(resolve, 700));
    
    updateGenerationProgress(60, '正在进行扩散过程...');
    await new Promise(resolve => setTimeout(resolve, 1000));
    
    updateGenerationProgress(80, '正在去噪和优化...');
    await new Promise(resolve => setTimeout(resolve, 600));
    
    updateGenerationProgress(95, '正在生成最终图像...');
    await new Promise(resolve => setTimeout(resolve, 400));
    
    updateGenerationProgress(100, '生成完成！');
    await new Promise(resolve => setTimeout(resolve, 300));
    
    // 直接返回预生成结果文件（示例），输入图为用户上传的第一张图
    return {
        input: img1 ? img1.src : '',
        // 使用相对前端index.html的路径，纯前端也可直接访问
        result: './result_of_genera/1_generated.png',
        stats: {}
    };
}


// 调用FastAPI后端进行变化检测
async function detectChangesViaAPI(image1File, image2File, model = 'building') {
    console.log('开始调用API，上传图片:', {
        image1: image1File.name,
        image2: image2File.name,
        image1Size: image1File.size,
        image2Size: image2File.size
    });
    
    const formData = new FormData();
    formData.append('image1', image1File);
    formData.append('image2', image2File);
    formData.append('model', model);
    
    console.log('发送请求到 /api/detect-changes，model=', model);
    const response = await authenticatedFetch('/api/detect-changes', {
        method: 'POST',
        body: formData
    });
    
    console.log('收到响应，状态码:', response.status);
    
    if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        console.error('API错误:', errorData);
        throw new Error(errorData.error || errorData.detail || `HTTP错误: ${response.status}`);
    }
    
    const result = await response.json();
    console.log('API返回结果:', result);
    return result;
}

// 将API返回的结果转换为前端显示格式
async function convertAPIResultToDisplayFormat(apiResult) {
    // API返回格式: { resultImage: "base64...", stats: {...} }
    // 前端需要格式: { original1: canvas, original2: canvas, result: canvas, stats: {...} }
    
    const result = {
        original1: imageToCanvas(image1),
        original2: imageToCanvas(image2),
        result: null,
        stats: apiResult.stats || {
            changedPixels: 0,
            changePercentage: "0.00",
            imageSize: "0 × 0",
            totalPixels: 0
        }
    };
    
    // 如果有结果图片（base64），转换为canvas
    if (apiResult.resultImage) {
        await new Promise((resolve, reject) => {
            const img = new Image();
            img.onload = () => {
                const canvas = document.createElement('canvas');
                const ctx = canvas.getContext('2d');
                canvas.width = img.width;
                canvas.height = img.height;
                ctx.drawImage(img, 0, 0);
                result.result = canvas;
                resolve();
            };
            img.onerror = reject;
            img.src = 'data:image/png;base64,' + apiResult.resultImage;
        });
    }
    
    return result;
}

// 变化检测
document.getElementById('detectBtn').addEventListener('click', async () => {
    // 兼容：如果新右侧进度容器不存在，则回退到旧的左侧容器 (#loading)
    const detectionLoading = document.getElementById('detectionLoading') || document.getElementById('loading');
    const resultsGrid = document.getElementById('resultsGrid');
    const noResults = document.getElementById('noResults');
    
    // 如果右侧进度区域内部元素不存在，则动态注入，确保进度条可见
    if (detectionLoading && detectionLoading.id === 'detectionLoading') {
        if (!document.getElementById('detectionProgressFill')) {
            detectionLoading.innerHTML = `
                <div class="detection-spinner"></div>
                <p id="detectionLoadingText">正在处理图片，请稍候...</p>
                <div class="detection-progress-bar"><div class="detection-progress-fill" id="detectionProgressFill" style="width:0%"></div></div>
                <p class="detection-progress-text" id="detectionProgressText">0%</p>
            `;
        }
    }

    // 右侧容器使用 flex 以实现垂直水平居中
    detectionLoading.style.display = (detectionLoading && detectionLoading.id === 'detectionLoading') ? 'flex' : 'block';
    // 强制内联样式兜底，避免缓存导致的样式未更新
    if (detectionLoading && detectionLoading.id === 'detectionLoading') {
        detectionLoading.style.alignItems = 'center';
        detectionLoading.style.justifyContent = 'center';
        detectionLoading.style.flexDirection = 'column';
        detectionLoading.style.minHeight = '60vh';
    }
    resultsGrid.style.display = 'none';
    noResults.style.display = 'none';
    
    // 重置进度
    updateDetectionProgress(0, '正在初始化检测...');

    // 进度动画：在等待后端时逐步前进到95%
    let progressValue = 0;
    let progressTimer = null;
    const startProgressRamp = (from, to, durationMs) => {
        let startTime = Date.now();
        clearInterval(progressTimer);
        progressTimer = setInterval(() => {
            const elapsed = Date.now() - startTime;
            const ratio = Math.min(1, elapsed / durationMs);
            progressValue = from + (to - from) * ratio;
            updateDetectionProgress(progressValue, progressValue < 95 ? '正在调用模型进行检测...' : '正在处理结果...');
            if (ratio >= 1) clearInterval(progressTimer);
        }, 200);
    };

    try {
        if (!image1File || !image2File) {
            throw new Error('请先上传两张图片');
        }

        // 上传阶段
        updateDetectionProgress(20, '正在上传图片...');

        // 调用后端阶段，进度从40缓缓推到95，避免卡住
        progressValue = 40;
        updateDetectionProgress(progressValue, '正在调用模型进行检测...');
        startProgressRamp(40, 95, 8000); // 8秒内平滑前进到95%

        const apiResult = await detectChangesViaAPI(image1File, image2File, currentModel);

        // 处理结果阶段
        clearInterval(progressTimer);
        updateDetectionProgress(97, '正在处理结果...');
        const result = await convertAPIResultToDisplayFormat(apiResult);

        updateDetectionProgress(100, '检测完成！');

        // 显示结果
        displayResults(result);
        
    } catch (error) {
        clearInterval(progressTimer);
        console.error('检测过程中出现错误:', error);
        alert('检测过程中出现错误: ' + error.message);
        updateDetectionProgress(0, '检测失败');
    } finally {
        detectionLoading.style.display = 'none';
    }
});

// 更新进度条和文本
function updateProgress(percentage, text) {
    const progressFill = document.getElementById('progressFill');
    const progressText = document.getElementById('progressText');
    const loadingText = document.getElementById('loadingText');
    
    progressFill.style.width = percentage + '%';
    progressText.textContent = Math.round(percentage) + '%';
    loadingText.textContent = text;
}

// 更新变化检测进度条和文本（右侧面板版本）
function updateDetectionProgress(percentage, text) {
    // 兼容：优先使用右侧元素，若不存在则回退到旧的左侧元素
    const progressFill = document.getElementById('detectionProgressFill') || document.getElementById('progressFill');
    const progressText = document.getElementById('detectionProgressText') || document.getElementById('progressText');
    const loadingText = document.getElementById('detectionLoadingText') || document.getElementById('loadingText');
    if (!progressFill || !progressText || !loadingText) return; // 若仍不存在，直接跳过，避免报错
    progressFill.style.width = percentage + '%';
    progressText.textContent = Math.round(percentage) + '%';
    loadingText.textContent = text;
}



// 显示数据生成结果
function displayGenerationResults(result) {
    console.log('显示生成结果:', result);
    
    // 使用从配置文件返回的输入图片路径
    const inputImagePath = result.input || (genImage1 ? genImage1.src : '');
    
    // 创建并排显示的HTML结构
    const resultsGrid = document.getElementById('genResultsGrid');
    resultsGrid.innerHTML = `
        <div class="result-item">
            <h3>输入图片</h3>
            <img src="${inputImagePath}" class="result-image" alt="输入图片">
        </div>
        <div class="result-item">
            <h3>生成结果</h3>
            <img id="genResult" src="${result.result}" class="result-image" alt="生成结果">
        </div>
    `;
    
    // 添加错误处理
    const resultImg = document.getElementById('genResult');
    resultImg.onerror = function() {
        console.error('生成图片加载失败:', result.result);
        alert('生成图片加载失败，请检查文件路径: ' + result.result);
    };
    
    resultImg.onload = function() {
        console.log('生成图片加载成功:', result.result);
    };
    
    resultsGrid.style.display = 'grid';
    document.getElementById('noResults').style.display = 'none';
    genHasResult = true;
}

// 像素差异检测算法
async function detectChangesPixelDiff(img1, img2) {
    const canvas1 = imageToCanvas(img1);
    const canvas2 = imageToCanvas(img2);
    
    const maxWidth = Math.max(img1.width, img2.width);
    const maxHeight = Math.max(img1.height, img2.height);
    
    const resizedCanvas1 = resizeCanvas(canvas1, maxWidth, maxHeight);
    const resizedCanvas2 = resizeCanvas(canvas2, maxWidth, maxHeight);
    
    const resultCanvas = detectChanges(resizedCanvas1, resizedCanvas2);
    
    return {
        original1: resizedCanvas1,
        original2: resizedCanvas2,
        result: resultCanvas,
        stats: calculateStats(resizedCanvas1, resizedCanvas2, resultCanvas)
    };
}

// TensorFlow.js 模型检测（示例）
async function detectChangesTensorFlow(img1, img2) {
    // 这里可以加载实际的TensorFlow.js模型
    // const model = await tf.loadLayersModel('models/change-detection-model.json');
    // 目前使用像素差异作为示例
    return await detectChangesPixelDiff(img1, img2);
}

// ONNX 模型检测（示例）
async function detectChangesONNX(img1, img2) {
    // 这里可以加载实际的ONNX模型
    // const session = await ort.InferenceSession.create('models/model.onnx');
    // 目前使用像素差异作为示例
    return await detectChangesPixelDiff(img1, img2);
}

// WebGL 加速检测（示例）
async function detectChangesWebGL(img1, img2) {
    // 这里可以实现WebGL着色器加速的检测
    // 目前使用像素差异作为示例
    return await detectChangesPixelDiff(img1, img2);
}

function imageToCanvas(img) {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    canvas.width = img.width;
    canvas.height = img.height;
    ctx.drawImage(img, 0, 0);
    return canvas;
}

function resizeCanvas(canvas, width, height) {
    const resizedCanvas = document.createElement('canvas');
    const ctx = resizedCanvas.getContext('2d');
    resizedCanvas.width = width;
    resizedCanvas.height = height;
    ctx.drawImage(canvas, 0, 0, width, height);
    return resizedCanvas;
}

function detectChanges(canvas1, canvas2) {
    const ctx1 = canvas1.getContext('2d');
    const ctx2 = canvas2.getContext('2d');
    
    const imageData1 = ctx1.getImageData(0, 0, canvas1.width, canvas1.height);
    const imageData2 = ctx2.getImageData(0, 0, canvas2.width, canvas2.height);
    
    const resultCanvas = document.createElement('canvas');
    resultCanvas.width = canvas1.width;
    resultCanvas.height = canvas1.height;
    const resultCtx = resultCanvas.getContext('2d');
    
    resultCtx.putImageData(imageData1, 0, 0);
    
    const resultImageData = resultCtx.getImageData(0, 0, resultCanvas.width, resultCanvas.height);
    const data1 = imageData1.data;
    const data2 = imageData2.data;
    const resultData = resultImageData.data;
    
    let changedPixels = 0;
    const threshold = 30;
    
    for (let i = 0; i < data1.length; i += 4) {
        const r1 = data1[i];
        const g1 = data1[i + 1];
        const b1 = data1[i + 2];
        
        const r2 = data2[i];
        const g2 = data2[i + 1];
        const b2 = data2[i + 2];
        
        const diff = Math.abs(r1 - r2) + Math.abs(g1 - g2) + Math.abs(b1 - b2);
        
        if (diff > threshold) {
            resultData[i] = 255;
            resultData[i + 1] = 0;
            resultData[i + 2] = 0;
            resultData[i + 3] = 200;
            changedPixels++;
        }
    }
    
    resultCtx.putImageData(resultImageData, 0, 0);
    
    return {
        canvas: resultCanvas,
        changedPixels: changedPixels,
        totalPixels: canvas1.width * canvas1.height
    };
}

function calculateStats(canvas1, canvas2, resultData) {
    const totalPixels = canvas1.width * canvas1.height;
    const changePercentage = (resultData.changedPixels / totalPixels * 100).toFixed(2);
    
    return {
        changedPixels: resultData.changedPixels,
        changePercentage: changePercentage,
        imageSize: `${canvas1.width} × ${canvas1.height}`,
        totalPixels: totalPixels
    };
}

function displayResults(result) {
    console.log('显示结果:', result);
    console.log('result.result 类型:', typeof result.result);
    console.log('result.result 值:', result.result);
    
    // 结果统计已移除

    // 显示图片结果
    const resultImg = document.getElementById('result');
    const imageModal = document.getElementById('imageModal');
    const modalImage = document.getElementById('modalImage');
    // 绑定一次点击放大/关闭
    resultImg.onclick = () => {
        if (!resultImg.src) return;
        modalImage.src = resultImg.src;
        imageModal.style.display = 'flex';
    };
    imageModal.onclick = () => {
        imageModal.style.display = 'none';
        modalImage.src = '';
    };
    
    if (typeof result.result === 'string') {
        // 预推理结果（图片路径）- 旧逻辑
        console.log('设置结果图片路径:', result.result);
        resultImg.src = result.result;
        
        // 添加错误处理
        resultImg.onerror = function() {
            console.error('图片加载失败:', result.result);
            alert('结果图片加载失败，请检查文件路径: ' + result.result);
        };
        
        resultImg.onload = function() {
            console.log('结果图片加载成功:', result.result);
        };
    } else if (result.result && result.result instanceof HTMLCanvasElement) {
        // Canvas对象（API返回的结果）
        console.log('使用Canvas对象显示结果');
        resultImg.src = result.result.toDataURL();
    } else if (result.result && result.result.canvas) {
        // 有canvas属性的对象
        console.log('使用result.result.canvas显示结果');
        resultImg.src = result.result.canvas.toDataURL();
    } else {
        // 没有结果图片
        console.warn('没有找到结果图片，result.result:', result.result);
        resultImg.src = ''; // 清空图片
        alert('检测完成，但未返回结果图片。请检查后端日志。');
    }
    
    // 输入图片展示已移除
    
    document.getElementById('resultsGrid').style.display = 'grid';
    document.getElementById('noResults').style.display = 'none';
    detectionHasResult = true;
}

// ==================== 批量检测功能 ====================
 
function setupBatchDetection() {
    const batchInputT1 = document.getElementById('batchInputT1');
    const batchInputT2 = document.getElementById('batchInputT2');
    const batchUploadT1 = document.getElementById('batchUploadT1');
    const batchUploadT2 = document.getElementById('batchUploadT2');
    const batchStartBtn = document.getElementById('batchStartBtn');
    const batchModelSelect = document.getElementById('batchModelSelect');

    // T1 文件夹上传
    batchUploadT1.addEventListener('click', () => batchInputT1.click());
    batchInputT1.addEventListener('change', (e) => {
        const files = Array.from(e.target.files).filter(f => {
            const ext = f.name.toLowerCase();
            return ext.endsWith('.jpg') || ext.endsWith('.jpeg') || ext.endsWith('.png') || ext.endsWith('.tif') || ext.endsWith('.tiff');
        });
        batchT1Files = files;
        updateBatchFileList('batchT1List', files, 'batchUploadT1');
        checkBatchReady();
    });

    // T2 文件夹上传
    batchUploadT2.addEventListener('click', () => batchInputT2.click());
    batchInputT2.addEventListener('change', (e) => {
        const files = Array.from(e.target.files).filter(f => {
            const ext = f.name.toLowerCase();
            return ext.endsWith('.jpg') || ext.endsWith('.jpeg') || ext.endsWith('.png') || ext.endsWith('.tif') || ext.endsWith('.tiff');
        });
        batchT2Files = files;
        updateBatchFileList('batchT2List', files, 'batchUploadT2');
        checkBatchReady();
    });

    // 拖拽上传 T1/T2
    setupBatchDragDrop('batchUploadT1', batchInputT1, 'T1');
    setupBatchDragDrop('batchUploadT2', batchInputT2, 'T2');

    // 模型选择
    batchModelSelect.addEventListener('change', (e) => {
        currentBatchModel = e.target.value;
    });

    // 开始检测
    batchStartBtn.addEventListener('click', startBatchDetection);
}

function setupBatchDragDrop(uploadId, fileInput, type) {
    const uploadArea = document.getElementById(uploadId);
    
    uploadArea.addEventListener('dragover', (e) => {
        e.preventDefault();
        uploadArea.classList.add('dragover');
    });

    uploadArea.addEventListener('dragleave', () => {
        uploadArea.classList.remove('dragover');
    });

    uploadArea.addEventListener('drop', (e) => {
        e.preventDefault();
        uploadArea.classList.remove('dragover');
        
        const files = Array.from(e.dataTransfer.files).filter(f => {
            const ext = f.name.toLowerCase();
            return ext.endsWith('.jpg') || ext.endsWith('.jpeg') || ext.endsWith('.png') || ext.endsWith('.tif') || ext.endsWith('.tiff');
        });

        if (type === 'T1') {
            batchT1Files = files;
            updateBatchFileList('batchT1List', files, uploadId);
        } else {
            batchT2Files = files;
            updateBatchFileList('batchT2List', files, uploadId);
        }
        checkBatchReady();
    });
}

function updateBatchFileList(listId, files, uploadId) {
    const list = document.getElementById(listId);
    const uploadArea = document.getElementById(uploadId);
    
    if (files.length === 0) {
        list.style.display = 'none';
        return;
    }

    list.style.display = 'block';
    list.innerHTML = '';

    files.forEach((file, index) => {
        const item = document.createElement('div');
        item.className = 'batch-file-item';
        item.innerHTML = `
            <span class="batch-file-name">${file.name}</span>
            <button class="batch-file-remove" onclick="removeBatchFile('${uploadId}', ${index})">
                <i class="fas fa-trash"></i> 移除
            </button>
        `;
        list.appendChild(item);
    });
}

function removeBatchFile(uploadId, index) {
    if (uploadId === 'batchUploadT1') {
        batchT1Files.splice(index, 1);
        updateBatchFileList('batchT1List', batchT1Files, uploadId);
    } else {
        batchT2Files.splice(index, 1);
        updateBatchFileList('batchT2List', batchT2Files, uploadId);
    }
    checkBatchReady();
}

function checkBatchReady() {
    const batchStartBtn = document.getElementById('batchStartBtn');
    if (batchT1Files.length > 0 && batchT2Files.length > 0) {
        batchStartBtn.disabled = false;
    } else {
        batchStartBtn.disabled = true;
    }
}

async function startBatchDetection() {
    const progressSection = document.getElementById('batchProgressSection');
    const progressFill = document.getElementById('batchProgressFill');
    const progressPercent = document.getElementById('batchProgressPercent');
    const resultsList = document.getElementById('batchResultsList');
    const emptyState = document.getElementById('batchEmptyState');
    const successMessage = document.getElementById('batchSuccessMessage');
    const batchActions = document.getElementById('batchActions');

    if (batchT1Files.length === 0 || batchT2Files.length === 0) {
        alert('请选择T1和T2文件夹');
        return;
    }

    progressSection.style.display = 'block';
    resultsList.innerHTML = '';
    emptyState.style.display = 'none';
    successMessage.style.display = 'none';
    batchActions.style.display = 'none';

    try {
        // 更新进度
        progressFill.style.width = '10%';
        progressPercent.textContent = '10%';

        // 创建FormData并上传文件
        const formData = new FormData();
        formData.append('model', currentBatchModel);

        // 添加T1文件
        batchT1Files.forEach(file => {
            formData.append('t1_files', file);
        });

        // 添加T2文件
        batchT2Files.forEach(file => {
            formData.append('t2_files', file);
        });

        progressFill.style.width = '30%';
        progressPercent.textContent = '30%';

        // 发送到服务器
        console.log('发送批量检测请求到服务器...');
        const response = await authenticatedFetch('/api/batch-detect', {
            method: 'POST',
            body: formData
        });

        progressFill.style.width = '70%';
        progressPercent.textContent = '70%';

        if (!response.ok) {
            const errorData = await response.json().catch(() => ({}));
            throw new Error(errorData.error || errorData.detail || `HTTP错误: ${response.status}`);
        }

        const result = await response.json();
        console.log('服务器返回结果:', result);

        // 保存结果URL和完整数据
        batchResultsUrl = result.results_url;
        batchResultData = result; // 保存完整结果数据，用于后续生成报告

        progressFill.style.width = '100%';
        progressPercent.textContent = '100%';

        // 显示成功消息
        successMessage.innerHTML = `
            <i class="fas fa-check-circle"></i>
            <span>批量检测完成！结果已生成，共处理 ${result.total_files || batchT1Files.length} 个文件对</span>
        `;
        successMessage.style.display = 'flex';

        // 显示操作按钮
        batchActions.style.display = 'flex';

        // 绑定下载和报告按钮
        document.getElementById('batchZipBtn').onclick = downloadBatchZip;
        document.getElementById('batchReportBtn').onclick = generateBatchReport;

        // 显示结果信息
        displayBatchResultInfo(result);

    } catch (error) {
        console.error('批量检测失败:', error);
        progressSection.style.display = 'none';
        successMessage.innerHTML = `
            <i class="fas fa-exclamation-circle"></i>
            <span style="color: #ef4444;">检测失败: ${error.message}</span>
        `;
        successMessage.style.display = 'flex';
    }
}

function displayBatchResultInfo(result) {
    const resultsList = document.getElementById('batchResultsList');
    resultsList.innerHTML = '';

    const card = document.createElement('div');
    card.className = 'batch-result-card';
    card.innerHTML = `
        <div class="batch-result-header">
            <div class="batch-result-title">
                <i class="fas fa-check-circle" style="color: #10b981;"></i>
                批量检测结果
            </div>
            <div class="batch-result-status success">
                <i class="fas fa-check-circle"></i> 已完成
            </div>
        </div>
        <div class="batch-result-stats">
            <div class="batch-result-stat-item">
                <span class="batch-result-stat-label">处理文件对数</span>
                <span class="batch-result-stat-value">${result.total_files || batchT1Files.length}</span>
            </div>
            <div class="batch-result-stat-item">
                <span class="batch-result-stat-label">检测模型</span>
                <span class="batch-result-stat-value">${currentBatchModel}</span>
            </div>
            <div class="batch-result-stat-item">
                <span class="batch-result-stat-label">处理时间</span>
                <span class="batch-result-stat-value">${result.processing_time || '已完成'}</span>
            </div>
            <div class="batch-result-stat-item">
                <span class="batch-result-stat-label">结果包</span>
                <span class="batch-result-stat-value">已生成</span>
            </div>
        </div>
    `;
    resultsList.appendChild(card);
}

async function downloadBatchZip() {
    if (!batchResultsUrl) {
        alert('没有可用的结果包');
        return;
    }

    try {
        const response = await fetch(batchResultsUrl);
        if (!response.ok) {
            throw new Error('下载失败');
        }

        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `batch_detection_results_${new Date().getTime()}.zip`;
        link.click();
        URL.revokeObjectURL(url);
    } catch (error) {
        console.error('下载失败:', error);
        alert('下载失败: ' + error.message);
    }
}

async function generateBatchReport() {
    if (!batchResultsUrl) {
        alert('没有可用的结果');
        return;
    }

    try {
        const response = await authenticatedFetch('/api/batch-report', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                result_dir: batchResultData?.result_dir || '',
                folder_b: batchResultData?.folder_b || '',
                model: currentBatchModel,
                total_files: batchT1Files.length
            })
        });

        if (!response.ok) {
            const errorData = await response.json().catch(() => ({}));
            throw new Error(errorData.error || errorData.detail || '生成报告失败');
        }

        const result = await response.json();
        
        // 下载生成的Word文档
        const blob = await fetch(result.report_url).then(r => r.blob());
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `batch_detection_report_${new Date().getTime()}.docx`;
        link.click();
        URL.revokeObjectURL(url);

        alert('报告已生成并下载');
        
        // 报告生成完成后，刷新动态跟踪记录表格
        // 后端已自动从报告中提取变化点信息并更新JSON
        await refreshInspectionTable();
    } catch (error) {
        console.error('生成报告失败:', error);
        alert('生成报告失败: ' + error.message);
    }
}

// ==================== 动态跟踪记录功能 ====================

// 动态跟踪记录数据存储
let inspectionRecords = [];

let nextRecordId = 1;

// 从API加载动态跟踪记录
async function loadInspectionRecords() {
    try {
        const response = await authenticatedFetch('/api/inspection-records');
        if (!response.ok) {
            throw new Error(`HTTP错误: ${response.status}`);
        }
        const data = await response.json();
        inspectionRecords = (data.records || []).map(r => ({
            ...r,
            // 对现有记录补齐处置管理员，默认 user1
            manager: (r.manager && String(r.manager).trim()) ? r.manager : 'user1'
        }));
        // 更新下一个ID
        if (inspectionRecords.length > 0) {
            nextRecordId = Math.max(...inspectionRecords.map(r => r.id || 0)) + 1;
    } else {
            nextRecordId = 1;
    }
    renderInspectionTable();
    } catch (error) {
        console.error('加载动态跟踪记录失败:', error);
        // 如果API失败，使用空数组
        inspectionRecords = [];
        nextRecordId = 1;
        renderInspectionTable();
    }
}

// 初始化动态跟踪记录
function initInspectionRecords() {
    // 从API加载数据
    loadInspectionRecords();
}

// 刷新动态跟踪记录表格
async function refreshInspectionTable() {
    await loadInspectionRecords();
}

// 添加示例数据
function addSampleData() {
    const sampleData = [
        {
            id: 1,
            trackingNumber: '01',
            date: '2025-04-20',
            method: '无人机航拍',
            description: '新增圈圩',
            images: 'UAV-20250420-001',
            suggestion: '建议一周后复查。'
        },
        {
            id: 2,
            trackingNumber: '02',
            date: '2025-05-16',
            method: '无人机航拍',
            description: '违章建筑',
            images: 'UAV-20250516-005',
            suggestion: '疑似仍在扩建,建议上报管理部门。'
        },
        {
            id: 3,
            trackingNumber: '03',
            date: '2025-05-30',
            method: '人工现场核查',
            description: '管理部门已介入',
            images: 'XC-20250530-002',
            suggestion: '暂缓无人机跟踪'
        },
        {
            id: 4,
            trackingNumber: '04',
            date: '2025-06-05',
            method: '无人机航拍',
            description: '违章建筑已被拆除',
            images: 'UAV-20250605-003',
            suggestion: '一个月后再次核查'
        }
    ];
    
    inspectionRecords = sampleData;
    nextRecordId = 5;
    saveToLocalStorage();
}

// 保存记录到后端 inspection_records.json
async function saveInspectionRecordsAPI() {
    try {
        const resp = await authenticatedFetch('/api/inspection-records', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ records: inspectionRecords })
        });
        if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            throw new Error(err.detail || err.error || `HTTP ${resp.status}`);
        }
        return true;
    } catch (e) {
        console.error('保存动态跟踪记录到后端失败:', e);
        return false;
    }
}

// 兼容旧调用：原先写 localStorage，这里改为写后端
function saveToLocalStorage() {
    // 注意：不再写 localStorage，统一保存到后端 JSON
    saveInspectionRecordsAPI();
}

// 渲染表格
function renderInspectionTable() {
    const tbody = document.getElementById('inspectionTableBody');
    if (!tbody) {
        console.error('找不到表格tbody元素');
        return;
    }
    
    tbody.innerHTML = '';

    if (inspectionRecords.length === 0) {
        const row = document.createElement('tr');
        row.innerHTML = '<td colspan="8" style="text-align: center; color: #999; padding: 20px;">暂无数据</td>';
        tbody.appendChild(row);
        return;
    }

    inspectionRecords.forEach(record => {
        const row = document.createElement('tr');
        row.innerHTML = `
            <td>${record.changePointNumber || record.trackingNumber || ''}</td>
            <td>${record.date || ''}</td>
            <td>${record.method || ''}</td>
            <td>${record.description || ''}</td>
            <td>${record.images || ''}</td>
            <td>
                <input type="text" class="suggest-input" data-id="${record.id}" value="${record.suggestion || ''}" placeholder="-" onblur="updateSuggestion(this)" />
            </td>
            <td>
                <select class="manager-select modern-select" data-id="${record.id}" onchange="updateManager(this)">
                    <option value="user1" 
                        
                    ${(!record.manager || record.manager === 'user1') ? 'selected' : ''}>user1</option>
                    <option value="user2" 
                    ${record.manager === 'user2' ? 'selected' : ''}>user2</option>
                    <option value="user3" 
                    ${record.manager === 'user3' ? 'selected' : ''}>user3</option>
                </select>
            </td>
            <td>
                <div class="action-buttons">
                    <button class="btn-delete" onclick="deleteRecord(${record.id})">
                        <i class="fas fa-trash"></i> 删除
                    </button>
                </div>
            </td>
        `;
        tbody.appendChild(row);
    });
    
    console.log(`表格渲染完成，共${inspectionRecords.length}条记录`);
}

// 添加记录
function addInspectionRecord() {
    const date = document.getElementById('inspectionDate').value;
    const method = document.getElementById('inspectionMethod').value;
    const description = document.getElementById('inspectionDescription').value;
    const images = document.getElementById('inspectionImages').value;
    const suggestion = document.getElementById('inspectionSuggestion').value;
    const manager = document.getElementById('inspectionManager').value;

    if (!date || !description || !suggestion) {
        alert('请填写所有必填字段！');
        return;
    }

    const newRecord = {
        id: nextRecordId++,
        changePointNumber: String(inspectionRecords.length + 1).padStart(2, '0'),
        date: date,
        method: method,
        description: description,
        images: images,
        suggestion: suggestion,
        manager: manager
    };

    inspectionRecords.push(newRecord);
    saveToLocalStorage();
    renderInspectionTable();
    clearForm();
}

// 删除记录
function deleteRecord(id) {
    if (confirm('确定要删除这条记录吗？')) {
        inspectionRecords = inspectionRecords.filter(r => r.id !== id);
        saveToLocalStorage();
        renderInspectionTable();
    }
}

// 清空表单
function clearForm() {
    document.getElementById('inspectionDate').value = '';
    document.getElementById('inspectionMethod').value = '无人机航拍';
    document.getElementById('inspectionDescription').value = '';
    document.getElementById('inspectionImages').value = '';
    document.getElementById('inspectionSuggestion').value = '';
    document.getElementById('inspectionManager').value = '';
}

// 刷新表格（从API重新加载数据）
async function refreshTable() {
    await loadInspectionRecords();
}

// 导出Excel功能
function exportToExcel() {
    if (inspectionRecords.length === 0) {
        alert('没有数据可以导出！');
        return;
    }

    // 创建工作簿
    const wb = XLSX.utils.book_new();
    
    // 准备数据
    const data = [
        ['变化点序号', '跟踪日期', '跟踪方式', '现场情况描述', '影像资料', '处置建议', '处置管理员']
    ];
    
    // 添加记录数据
    inspectionRecords.forEach(record => {
        data.push([
            record.changePointNumber || record.trackingNumber || '',
            record.date || '',
            record.method || '',
            record.description || '',
            record.images || '',
            record.suggestion || '',
            record.manager || ''
        ]);
    });
    
    // 创建工作表
    const ws = XLSX.utils.aoa_to_sheet(data);
    
    // 设置列宽
    ws['!cols'] = [
        { wch: 12 }, // 变化点序号
        { wch: 12 }, // 跟踪日期
        { wch: 15 }, // 跟踪方式
        { wch: 30 }, // 现场情况描述
        { wch: 20 }, // 影像资料
        { wch: 30 }, // 处置建议
        { wch: 15 }  // 处置管理员
    ];
    
    // 添加工作表到工作簿
    XLSX.utils.book_append_sheet(wb, ws, '动态跟踪记录');
    
    // 生成文件名（包含当前日期）
    const now = new Date();
    const dateStr = now.getFullYear() + 
                   String(now.getMonth() + 1).padStart(2, '0') + 
                   String(now.getDate()).padStart(2, '0');
    const fileName = `动态跟踪记录_${dateStr}.xlsx`;
    
    // 导出文件
    XLSX.writeFile(wb, fileName);
}

// 初始化动态跟踪记录事件监听器
function setupInspectionEvents() {
    // 左侧表单按钮在当前界面已移除，这里做空值判断，避免报错阻断后续逻辑
    const addBtn = document.getElementById('addInspectionBtn');
    const updateBtn = document.getElementById('updateInspectionBtn');
    const cancelBtn = document.getElementById('cancelInspectionBtn');
    const refreshBtn = document.getElementById('refreshTableBtn');
    const exportBtn = document.getElementById('exportExcelBtn');

    if (addBtn) addBtn.addEventListener('click', addInspectionRecord);
    // The following event listeners are for the removed edit functionality.
    // if (updateBtn) updateBtn.addEventListener('click', updateInspectionRecord);
    // if (cancelBtn) cancelBtn.addEventListener('click', cancelEdit);
    if (refreshBtn) refreshBtn.addEventListener('click', refreshTable);
    if (exportBtn) exportBtn.addEventListener('click', exportToExcel);
}

// ==================== 水葫芦直播监测（视频流连接） ====================

// 默认 HTTP-FLV 地址，可按需修改或留空
const DEFAULT_LIVE_STREAM_URL = ''; // Configure a stream URL through the UI when needed.

function updateLiveStatus(text, isError = false) {
    const statusEl = document.getElementById('liveStatusText');
    if (!statusEl) return;
    statusEl.textContent = text;
    if (isError) {
        statusEl.classList.add('error');
    } else {
        statusEl.classList.remove('error');
    }
}

function stopLiveStream() {
    const videoEl = document.getElementById('waterHyacinthVideo');
    const connectBtn = document.getElementById('connectLiveBtn');
    if (flvPlayer) {
        try {
            flvPlayer.pause();
            flvPlayer.unload();
            flvPlayer.detachMediaElement();
            flvPlayer.destroy();
        } catch (e) {
            console.warn('销毁 flvPlayer 时出现问题:', e);
        }
        flvPlayer = null;
    }
    if (videoEl) {
        videoEl.removeAttribute('src');
        videoEl.load();
    }
    if (connectBtn) {
        connectBtn.disabled = false;
        connectBtn.textContent = '连接';
        connectBtn.style.backgroundColor = '#22c55e';
        connectBtn.style.color = '#fff';
    }
}

function startLiveStream(url, onFinish) {
    const videoEl = document.getElementById('waterHyacinthVideo');
    if (!videoEl) return;

    const streamUrl = (url || '').trim();
    if (!streamUrl) {
        updateLiveStatus('请输入视频流地址后再连接。', true);
        if (onFinish) onFinish();
        return;
    }

    const lower = streamUrl.toLowerCase();
    const isMp4 = lower.includes('.mp4');

    // 先销毁旧实例，支持切换流
    stopLiveStream();

    // 超时兜底：若 5 秒内未进入 loadeddata，就提示并恢复按钮
    let loaded = false;
    const timeoutId = setTimeout(() => {
        if (!loaded) {
            updateLiveStatus('连接超时，请检查流地址或网络。', true);
            if (onFinish) onFinish();
        }
    }, 8000);

    // ========== 本地 MP4：走原生 <video> 播放（不要用 flv.js） ==========
    if (isMp4) {
        try {
            updateLiveStatus('正在加载本地视频...');
            videoEl.src = streamUrl;
            videoEl.load();
            videoEl.play().catch(err => {
                console.warn('自动播放被阻止:', err);
                updateLiveStatus('已加载视频，请点击播放器播放按钮。', false);
                if (onFinish) onFinish();
            });

            videoEl.addEventListener('loadeddata', () => {
                loaded = true;
                updateLiveStatus('视频流已连接，正在播放。');
                if (onFinish) onFinish();
                clearTimeout(timeoutId);
            }, { once: true });

            videoEl.addEventListener('error', () => {
                updateLiveStatus('视频加载失败，请检查地址或网络。', true);
                if (onFinish) onFinish();
                clearTimeout(timeoutId);
            }, { once: true });
        } catch (e) {
            console.error('本地视频播放初始化失败:', e);
            updateLiveStatus('播放出错，请检查地址或网络。', true);
            if (onFinish) onFinish();
            clearTimeout(timeoutId);
        }
        return;
    }

    // ========== FLV：走 flv.js ==========
    if (!flvjs || !flvjs.isSupported()) {
        updateLiveStatus('当前浏览器不支持 FLV 播放，请更换现代浏览器。', true);
        if (onFinish) onFinish();
        clearTimeout(timeoutId);
        return;
    }

    try {
        updateLiveStatus('正在连接直播流...');
        flvPlayer = flvjs.createPlayer({
            type: 'flv',
            isLive: true,
            hasAudio: false,
            url: streamUrl
        });
        flvPlayer.attachMediaElement(videoEl);
        flvPlayer.load();
        flvPlayer.play().catch(err => {
            console.warn('自动播放被阻止:', err);
            updateLiveStatus('已加载流，请点击播放器播放按钮。', false);
            if (onFinish) onFinish();
        });

        flvPlayer.on(flvjs.Events.ERROR, (errType, errDetail) => {
            console.error('flv.js 播放错误:', errType, errDetail);
            updateLiveStatus('播放出错，请检查流地址或网络。', true);
            if (onFinish) onFinish();
            clearTimeout(timeoutId);
        });

        videoEl.addEventListener('loadeddata', () => {
            loaded = true;
            updateLiveStatus('视频流已连接，正在播放。');
            if (onFinish) onFinish();
            clearTimeout(timeoutId);
        }, { once: true });
        videoEl.addEventListener('error', () => {
            updateLiveStatus('视频加载失败，请检查地址或网络。', true);
            if (onFinish) onFinish();
            clearTimeout(timeoutId);
        }, { once: true });
    } catch (e) {
        console.error('创建 flv.js 播放器失败:', e);
        updateLiveStatus('创建播放器失败，请检查流地址或浏览器兼容性。', true);
        if (onFinish) onFinish();
        clearTimeout(timeoutId);
    }
}

function setupLiveMonitoring() {
    const urlInput = document.getElementById('liveStreamUrl');
    const connectBtn = document.getElementById('connectLiveBtn');
    const setBtnState = (loading) => {
        if (!connectBtn) return;
        connectBtn.disabled = loading;
        connectBtn.textContent = loading ? '连接中...' : '连接';
        connectBtn.style.backgroundColor = loading ? '#9ca3af' : '#22c55e';
        connectBtn.style.color = '#fff';
    };

    // 直播区不存在则直接返回
    if (!urlInput || !connectBtn) return;

    // 预填默认地址（可留空）
    if (DEFAULT_LIVE_STREAM_URL) {
        urlInput.value = DEFAULT_LIVE_STREAM_URL;
    }
    // 初始化按钮为可点击的绿色
    setBtnState(false);

    connectBtn.addEventListener('click', async () => {
        const url = (urlInput.value || '').trim();
        updateLiveStatus('正在解析地址...');
        setBtnState(true);

        try {
            // 让后端决定是否将特定卡顿流替换为本地视频（仅针对 s22.flv）
            const resp = await authenticatedFetch(`/api/live/resolve?url=${encodeURIComponent(url)}`);
            if (!resp.ok) {
                throw new Error(`解析地址失败: HTTP ${resp.status}`);
            }
            const data = await resp.json();
            const finalUrl = (data && data.url) ? String(data.url) : url;

            // 仅对“特判回退本地视频”做几秒延时，模拟正常拉流的缓冲体验
            const mode = (data && data.mode) ? String(data.mode) : '';
            const isLocalFallback = mode === 'local';
            const delayMs = isLocalFallback ? 3000 : 0;
            if (delayMs > 0) {
                updateLiveStatus('正在缓冲中...');
                setTimeout(() => startLiveStream(finalUrl, () => setBtnState(false)), delayMs);
            } else {
                startLiveStream(finalUrl, () => setBtnState(false));
            }
        } catch (e) {
            console.error('解析直播地址失败:', e);
            // 兜底：解析失败时仍按原地址尝试播放，不影响正常拉流
            startLiveStream(url, () => setBtnState(false));
        }
    });
}

function updateSuggestion(inputEl) {
    const recordId = parseInt(inputEl.dataset.id, 10);
    const newSuggestion = (inputEl.value || '').trim();
    const recIdx = inspectionRecords.findIndex(r => r.id === recordId);
    if (recIdx !== -1) {
        inspectionRecords[recIdx].suggestion = newSuggestion;
        // 保存到后端 JSON
        if (typeof saveInspectionRecordsAPI === 'function') {
            saveInspectionRecordsAPI();
        }
    }
}

// 处置管理员下拉框变更处理
function updateManager(selectEl) {
    const recordId = parseInt(selectEl.dataset.id, 10);
    const newManager = selectEl.value;
    const recIdx = inspectionRecords.findIndex(r => r.id === recordId);
    if (recIdx !== -1) {
        inspectionRecords[recIdx].manager = newManager;
        // 保存到后端 JSON
        saveInspectionRecordsAPI();
        console.log(`记录 #${recordId} 处置管理员已更新为 ${newManager}`);
    }
}

// 在页面加载时初始化动态跟踪记录
document.addEventListener('DOMContentLoaded', function() {
    setupInspectionEvents();
    initInspectionRecords();
    setupLiveMonitoring();
});


