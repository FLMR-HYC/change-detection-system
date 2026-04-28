/**
 * 认证工具函数
 * 用于管理用户登录状态和Token
 */

// API基础URL（如果后端不在同一域名，需要配置）
const API_BASE_URL = '';

/**
 * 获取存储的Token
 */
function getToken() {
    return localStorage.getItem('auth_token');
}

/**
 * 保存Token
 */
function saveToken(token) {
    localStorage.setItem('auth_token', token);
}

/**
 * 删除Token（登出）
 */
function removeToken() {
    localStorage.removeItem('auth_token');
    localStorage.removeItem('user_info');
}

/**
 * 获取用户信息
 */
function getUserInfo() {
    const userInfo = localStorage.getItem('user_info');
    if (userInfo) {
        try {
            return JSON.parse(userInfo);
        } catch (e) {
            return null;
        }
    }
    return null;
}

/**
 * 检查是否已登录
 */
function isAuthenticated() {
    return !!getToken();
}

/**
 * 带认证的Fetch请求
 */
async function authenticatedFetch(url, options = {}) {
    const token = getToken();
    
    // 设置默认 headers
    // 注意：当 body 是 FormData 时，不能手动设置 Content-Type，否则会破坏 multipart boundary，导致后端无法解析文件字段
    const isFormDataBody = typeof FormData !== 'undefined' && options.body instanceof FormData;
    const headers = {
        ...(isFormDataBody ? {} : { 'Content-Type': 'application/json' }),
        ...options.headers
    };
    
    // 如果有Token，添加到Authorization header
    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
    }
    
    const response = await fetch(API_BASE_URL + url, {
        ...options,
        headers
    });
    
    // 如果返回401未授权，说明Token过期或无效，清除Token并跳转到登录页
    if (response.status === 401) {
        removeToken();
        window.location.href = '/login.html';
        throw new Error('登录已过期，请重新登录');
    }
    
    return response;
}

/**
 * 登出
 */
async function logout() {
    try {
        // 调用后端登出接口（如果有）
        const token = getToken();
        if (token) {
            await authenticatedFetch('/api/auth/logout', {
                method: 'POST'
            }).catch(() => {
                // 即使后端登出失败，也清除本地Token
            });
        }
    } catch (error) {
        console.error('登出错误:', error);
    } finally {
        // 清除本地Token
        removeToken();
        // 跳转到登录页
        window.location.href = '/login.html';
    }
}

/**
 * 检查登录状态，如果未登录则跳转
 */
function requireAuth() {
    if (!isAuthenticated()) {
        window.location.href = '/login.html';
        return false;
    }
    return true;
}

// 导出函数（如果使用模块化）
if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
        getToken,
        saveToken,
        removeToken,
        getUserInfo,
        isAuthenticated,
        authenticatedFetch,
        logout,
        requireAuth
    };
}
