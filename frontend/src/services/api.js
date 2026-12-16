export function normalizeMediaUrl(url) {
  if (!url || typeof url !== 'string') return '';
  if (url.startsWith('https://')) {
    return url;
  }
  if (url.includes('/media/')) {
    const idx = url.indexOf('/media/');
    return url.substring(idx);
  }
  return url;
}

export function getApiBaseUrl() {
  const envUrl = import.meta.env.VITE_API_BASE_URL;
  if (typeof window !== 'undefined' && window.location) {
    try {
      const currentHost = window.location.hostname;
      const currentPort = window.location.port;
      // Local development fallback
      if (currentHost === '127.0.0.1' || currentHost === 'localhost') {
        if (currentPort === '5174') {
          return envUrl || 'http://127.0.0.1:8001/api/v1';
        }
        return envUrl || 'http://127.0.0.1:8000/api/v1';
      }
      // Production on supplivix.com or www.supplivix.com
      if (currentHost === 'supplivix.com' || currentHost.endsWith('.supplivix.com')) {
        return envUrl || 'https://api.supplivix.com/api/v1';
      }
      return envUrl || 'https://api.supplivix.com/api/v1';
    } catch {
      return envUrl || 'https://api.supplivix.com/api/v1';
    }
  }
  return envUrl || 'https://api.supplivix.com/api/v1';
}

function getSessionKey() {
  let key = localStorage.getItem('splv_session_key');
  if (!key) {
    key = 'sess_' + Math.random().toString(36).substring(2, 15) + Math.random().toString(36).substring(2, 15);
    localStorage.setItem('splv_session_key', key);
  }
  return key;
}

let cachedCsrfToken = null;

function getCookie(name) {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(new RegExp('(^|;\\s*)(' + name + ')=([^;]*)'));
  return match ? decodeURIComponent(match[3]) : null;
}

async function refreshCsrfToken(baseUrl) {
  try {
    const res = await fetch(`${baseUrl}/auth/csrf/`, {
      method: 'GET',
      credentials: 'include',
      headers: { 'X-Session-Key': getSessionKey() },
    });
    const payload = await res.json().catch(() => ({}));
    if (payload?.csrfToken) {
      cachedCsrfToken = payload.csrfToken;
      return cachedCsrfToken;
    }
  } catch {
    // ignore
  }
  return getCookie('csrftoken');
}

export async function apiRequest(endpoint, options = {}, _csrfRetried = false) {
  const baseUrl = getApiBaseUrl();
  const url = `${baseUrl}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
  const csrfToken = getCookie('csrftoken') || cachedCsrfToken;
  const headers = {
    'Content-Type': 'application/json',
    'X-Session-Key': getSessionKey(),
    ...(csrfToken ? { 'X-CSRFToken': csrfToken } : {}),
    ...(options.headers || {}),
  };

  const isFormData =
    Boolean(options.body) &&
    ((typeof FormData !== 'undefined' && options.body instanceof FormData) ||
      (typeof window !== 'undefined' && window.FormData && options.body instanceof window.FormData) ||
      Object.prototype.toString.call(options.body) === '[object FormData]' ||
      options.body?.constructor?.name === 'FormData');

  if (isFormData) {
    delete headers['Content-Type'];
    delete headers['content-type'];
  }

  const config = {
    ...options,
    headers,
    credentials: 'include',
  };

  const response = await fetch(url, config);
  const data = await response.json().catch(() => ({}));

  if (data && typeof data === 'object' && data.csrfToken) {
    cachedCsrfToken = data.csrfToken;
  }

  const method = (options.method || 'GET').toUpperCase();
  if (
    !response.ok &&
    response.status === 403 &&
    !_csrfRetried &&
    method !== 'GET' &&
    method !== 'HEAD' &&
    /csrf/i.test(data.message || data.detail || '')
  ) {
    const freshToken = await refreshCsrfToken(baseUrl);
    if (freshToken) {
      return apiRequest(endpoint, options, true);
    }
  }

  if (!response.ok) {
    const error = new Error(data.message || data.detail || 'API request failed');
    error.status = response.status;
    error.data = data;
    error.code = data.code;
    error.fields = data.fields || {};
    throw error;
  }

  return data;
}

function parseDownloadFilename(contentDisposition, fallbackName) {
  if (!contentDisposition || typeof contentDisposition !== 'string') return fallbackName;
  const match = contentDisposition.match(/filename="?([^";]+)"?/i);
  return match && match[1] ? match[1].trim() : fallbackName;
}

function triggerBlobDownload(blob, filename) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (typeof window.URL?.createObjectURL !== 'function') return;
  const objectUrl = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => {
    if (typeof window.URL?.revokeObjectURL === 'function') {
      window.URL.revokeObjectURL(objectUrl);
    }
  }, 1000);
}

async function fetchAdminBinary(endpoint) {
  const baseUrl = getApiBaseUrl();
  const url = `${baseUrl}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
  const response = await fetch(url, {
    method: 'GET',
    credentials: 'include',
    headers: {
      'X-Session-Key': getSessionKey(),
    },
  });

  if (!response.ok) {
    const errData = await response.json().catch(() => ({}));
    const error = new Error(errData.message || 'Download request failed');
    error.status = response.status;
    error.data = errData;
    throw error;
  }

  const blob = await response.blob();
  const contentDisposition = response.headers?.get?.('Content-Disposition') || '';
  return { blob, contentDisposition };
}

export const api = {
  // Heartbeat & Health Check (Keeps Render and Neon active)
  healthCheck: (quick = false) => apiRequest(`/health/${quick ? '?quick=1' : ''}`),

  // Public settings
  getPublicSettings: () => apiRequest('/settings/public/'),

  // Waitlist
  joinWaitlist: (email, websiteHoneypot = '') =>
    apiRequest('/waitlist/', {
      method: 'POST',
      body: JSON.stringify({ email, website: websiteHoneypot }),
    }),

  // Contact
  submitContact: (payload) =>
    apiRequest('/contact/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Catalog
  getCategories: () => apiRequest('/categories/'),
  getProducts: (params = {}) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, val]) => {
      if (val !== undefined && val !== null && val !== '') {
        query.append(key, val);
      }
    });
    const queryString = query.toString();
    return apiRequest(`/products/${queryString ? `?${queryString}` : ''}`);
  },
  getProduct: (slug) => apiRequest(`/products/${slug}/`),
  getProductReviews: (slug) => apiRequest(`/products/${slug}/reviews/`),
  createReview: (slug, payload) =>
    apiRequest(`/products/${slug}/reviews/create/`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Cart
  getCart: () => apiRequest('/cart/'),
  addToCart: (productId, quantity = 1) =>
    apiRequest('/cart/items/', {
      method: 'POST',
      body: JSON.stringify({ product_id: productId, quantity }),
    }),
  updateCartItem: (itemId, quantity) =>
    apiRequest(`/cart/items/${itemId}/`, {
      method: 'PATCH',
      body: JSON.stringify({ quantity }),
    }),
  removeCartItem: (itemId) =>
    apiRequest(`/cart/items/${itemId}/`, {
      method: 'DELETE',
    }),
  applyCoupon: (code) =>
    apiRequest('/cart/coupon/', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  removeCoupon: () =>
    apiRequest('/cart/coupon/delete/', {
      method: 'DELETE',
    }),
  mergeCart: (sessionKey) =>
    apiRequest('/cart/merge/', {
      method: 'POST',
      body: JSON.stringify({ session_key: sessionKey }),
    }),

  // Checkout and Orders
  getCheckoutQuote: (payload = {}) =>
    apiRequest('/checkout/quote/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  placeOrder: (payload) =>
    apiRequest('/orders/create/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getOrders: () => apiRequest('/orders/'),
  getOrder: (number) => apiRequest(`/orders/${number}/`),
  cancelOrder: (number) =>
    apiRequest(`/orders/${number}/cancel/`, {
      method: 'POST',
    }),
  trackOrder: (orderNumber, phone) =>
    apiRequest('/orders/track/', {
      method: 'POST',
      body: JSON.stringify({ order_number: orderNumber, phone }),
    }),

  // Certificates
  getCertificates: () => apiRequest('/certificates/'),

  // Promotional Offers & Deals
  getOffers: () => apiRequest('/offers/'),

  // Auth
  register: (payload) =>
    apiRequest('/auth/register/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  login: (payload) =>
    apiRequest('/auth/login/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  logout: () =>
    apiRequest('/auth/logout/', {
      method: 'POST',
    }),
  getMe: () => apiRequest('/auth/me/'),
  changePassword: (payload) =>
    apiRequest('/auth/change-password/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  requestPasswordReset: (email) =>
    apiRequest('/auth/password-reset/request/', {
      method: 'POST',
      body: JSON.stringify({ email }),
    }),
  confirmPasswordReset: (payload) =>
    apiRequest('/auth/password-reset/confirm/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Admin Dashboard (/api/v1/admin/)
  getAdminOverview: () => apiRequest('/admin/overview/'),
  getAdminProducts: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/products/${q ? `?${q}` : ''}`);
  },
  getAdminProductDetail: (id) => apiRequest(`/admin/products/${id}/`),
  createAdminProduct: (payload) =>
    apiRequest('/admin/products/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAdminProduct: (id, payload) =>
    apiRequest(`/admin/products/${id}/`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteAdminProduct: (id) =>
    apiRequest(`/admin/products/${id}/`, {
      method: 'DELETE',
    }),
  bulkUpdateProductStatus: (ids, is_active) =>
    apiRequest('/admin/products/bulk-status/', {
      method: 'POST',
      body: JSON.stringify({ ids, is_active }),
    }),
  importAdminProductsCSV: (formData) =>
    apiRequest('/admin/products/import-csv/', {
      method: 'POST',
      body: formData,
    }),
  translateProductToUrdu: (payload) =>
    apiRequest('/admin/products/translate-urdu/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  uploadProductImage: (productId, formData) =>
    apiRequest(`/admin/products/${productId}/images/`, {
      method: 'POST',
      body: formData,
    }),
  updateProductImage: (productId, imageId, formData) =>
    apiRequest(`/admin/products/${productId}/images/${imageId}/`, {
      method: 'PATCH',
      body: formData,
    }),
  deleteProductImage: (productId, imageId) =>
    apiRequest(`/admin/products/${productId}/images/${imageId}/`, {
      method: 'DELETE',
    }),
  addProductFAQ: (productId, payload) =>
    apiRequest(`/admin/products/${productId}/faqs/`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteProductFAQ: (productId, faqId) =>
    apiRequest(`/admin/products/${productId}/faqs/${faqId}/`, {
      method: 'DELETE',
    }),
  getProductQRBlob: (id, { format = 'png', size = 512 } = {}) =>
    fetchAdminBinary(
      `/admin/products/${id}/qr/?format=${encodeURIComponent(format)}&size=${encodeURIComponent(size)}`
    ),
  downloadProductQR: async (id, { format = 'png', size = 1024 } = {}) => {
    const safeFormat = format === 'svg' ? 'svg' : 'png';
    const { blob, contentDisposition } = await fetchAdminBinary(
      `/admin/products/${id}/qr/?format=${safeFormat}&size=${encodeURIComponent(size)}`
    );
    const filename = parseDownloadFilename(contentDisposition, `supplivix-product-${id}-qr.${safeFormat}`);
    triggerBlobDownload(blob, filename);
    return filename;
  },
  downloadProductQRLabel: async (id, { size = 'medium', format = 'png', logo = false } = {}) => {
    const safeFormat = format === 'svg' ? 'svg' : 'png';
    const safeSize = ['small', 'medium', 'large'].includes(size) ? size : 'medium';
    const { blob, contentDisposition } = await fetchAdminBinary(
      `/admin/products/${id}/qr/label/?size=${encodeURIComponent(safeSize)}&format=${encodeURIComponent(safeFormat)}&logo=${logo ? 'true' : 'false'}`
    );
    const filename = parseDownloadFilename(
      contentDisposition,
      `supplivix-product-${id}-label-${safeSize}.${safeFormat}`
    );
    triggerBlobDownload(blob, filename);
    return filename;
  },
  downloadBulkProductQR: async (ids = []) => {
    const query = Array.isArray(ids) && ids.length > 0 ? `?ids=${ids.join(',')}` : '';
    const { blob, contentDisposition } = await fetchAdminBinary(`/admin/products/qr/bulk/${query}`);
    const filename = parseDownloadFilename(contentDisposition, 'supplivix-products-qr.zip');
    triggerBlobDownload(blob, filename);
    return filename;
  },

  // Categories
  getAdminCategories: () => apiRequest('/admin/categories/'),
  createAdminCategory: (payload) =>
    apiRequest('/admin/categories/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAdminCategory: (id, payload) =>
    apiRequest(`/admin/categories/${id}/`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteAdminCategory: (id) =>
    apiRequest(`/admin/categories/${id}/`, {
      method: 'DELETE',
    }),
  reorderAdminCategories: (order) =>
    apiRequest('/admin/categories/reorder/', {
      method: 'POST',
      body: JSON.stringify({ order }),
    }),

  // Orders
  getAdminOrders: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/orders/${q ? `?${q}` : ''}`);
  },
  getAdminOrderDetail: (number) => apiRequest(`/admin/orders/${number}/`),
  transitionAdminOrder: (number, status, notes = '') =>
    apiRequest(`/admin/orders/${number}/transition/`, {
      method: 'POST',
      body: JSON.stringify({ status, notes }),
    }),
  markAdminOrderCODCollected: (number) =>
    apiRequest(`/admin/orders/${number}/mark-cod-collected/`, {
      method: 'POST',
    }),

  // Coupons
  getAdminCoupons: () => apiRequest('/admin/coupons/'),
  createAdminCoupon: (payload) =>
    apiRequest('/admin/coupons/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAdminCoupon: (id, payload) =>
    apiRequest(`/admin/coupons/${id}/`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteAdminCoupon: (id) =>
    apiRequest(`/admin/coupons/${id}/`, {
      method: 'DELETE',
    }),
  generateAdminCouponCode: (prefix = 'SPLV') =>
    apiRequest(`/admin/coupons/generate-code/?prefix=${prefix}`),
  getAdminCouponRedemptions: (id) =>
    apiRequest(`/admin/coupons/${id}/redemptions/`),

  // Shipping & Settings
  getAdminSettings: () => apiRequest('/admin/settings/'),
  updateAdminSettings: (payload) =>
    apiRequest('/admin/settings/', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  // Certificates
  getAdminCertificates: () => apiRequest('/admin/certificates/'),
  createAdminCertificate: (formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest('/admin/certificates/', {
      method: 'POST',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  updateAdminCertificate: (id, formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest(`/admin/certificates/${id}/`, {
      method: 'PATCH',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  deleteAdminCertificate: (id) =>
    apiRequest(`/admin/certificates/${id}/`, {
      method: 'DELETE',
    }),

  // Offers & Deals Management
  getAdminOffers: () => apiRequest('/admin/offers/'),
  createAdminOffer: (formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest('/admin/offers/', {
      method: 'POST',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  updateAdminOffer: (id, formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest(`/admin/offers/${id}/`, {
      method: 'PATCH',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  deleteAdminOffer: (id) =>
    apiRequest(`/admin/offers/${id}/`, {
      method: 'DELETE',
    }),

  // Hero Banners Management
  getHeroSlides: () => apiRequest('/hero-slides/'),
  getAdminHeroSlides: () => apiRequest('/admin/hero-slides/'),
  getAdminHeroSlideDetail: (id) => apiRequest(`/admin/hero-slides/${id}/`),
  createAdminHeroSlide: (formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest('/admin/hero-slides/', {
      method: 'POST',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  updateAdminHeroSlide: (id, formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest(`/admin/hero-slides/${id}/`, {
      method: 'PATCH',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  deleteAdminHeroSlide: (id) =>
    apiRequest(`/admin/hero-slides/${id}/`, {
      method: 'DELETE',
    }),

  // Sale Events & Campaigns (Seasonal & Occasion Engine)
  getActiveSaleEvent: () => apiRequest('/sale-events/active/'),
  getSaleEventDetail: (slug) => apiRequest(`/sale-events/${slug}/`),
  getAdminSaleEvents: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/sale-events/${q ? `?${q}` : ''}`);
  },
  getAdminSaleEventDetail: (id) => apiRequest(`/admin/sale-events/${id}/`),
  createAdminSaleEvent: (formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest('/admin/sale-events/', {
      method: 'POST',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  updateAdminSaleEvent: (id, formDataOrPayload) => {
    const isForm =
      Boolean(formDataOrPayload) &&
      ((typeof FormData !== 'undefined' && formDataOrPayload instanceof FormData) ||
        (typeof window !== 'undefined' && window.FormData && formDataOrPayload instanceof window.FormData) ||
        Object.prototype.toString.call(formDataOrPayload) === '[object FormData]');
    return apiRequest(`/admin/sale-events/${id}/`, {
      method: 'PATCH',
      body: isForm ? formDataOrPayload : JSON.stringify(formDataOrPayload),
    });
  },
  deleteAdminSaleEvent: (id) =>
    apiRequest(`/admin/sale-events/${id}/`, {
      method: 'DELETE',
    }),
  toggleAdminSaleEvent: (id) =>
    apiRequest(`/admin/sale-events/${id}/toggle/`, {
      method: 'POST',
    }),
  duplicateAdminSaleEvent: (id) =>
    apiRequest(`/admin/sale-events/${id}/duplicate/`, {
      method: 'POST',
    }),
  extendAdminSaleEvent: (id, payload = {}) =>
    apiRequest(`/admin/sale-events/${id}/extend/`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  endNowAdminSaleEvent: (id) =>
    apiRequest(`/admin/sale-events/${id}/end-now/`, {
      method: 'POST',
    }),
  previewAdminSaleEvent: (payload) =>
    apiRequest('/admin/sale-events/preview/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getAdminSaleEventReport: (id) =>
    apiRequest(`/admin/sale-events/${id}/report/`),

  // Customers
  getAdminCustomers: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/customers/${q ? `?${q}` : ''}`);
  },
  getAdminCustomerOrders: (id) =>
    apiRequest(`/admin/customers/${id}/orders/`),
  toggleAdminCustomer: (id) =>
    apiRequest(`/admin/customers/${id}/toggle-status/`, {
      method: 'POST',
    }),

  // Reviews
  getAdminReviews: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/reviews/${q ? `?${q}` : ''}`);
  },
  moderateAdminReview: (id, approved) =>
    apiRequest(`/admin/reviews/${id}/moderate/`, {
      method: 'POST',
      body: JSON.stringify({ approved }),
    }),
  deleteAdminReview: (id) =>
    apiRequest(`/admin/reviews/${id}/`, {
      method: 'DELETE',
    }),

  // Messages & Waitlist
  getAdminMessages: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/messages/${q ? `?${q}` : ''}`);
  },
  markAdminMessageRead: (id) =>
    apiRequest(`/admin/messages/${id}/mark-read/`, {
      method: 'POST',
    }),
  toggleAdminMessageHandled: (id) =>
    apiRequest(`/admin/messages/${id}/toggle-handled/`, {
      method: 'POST',
    }),
  getAdminWaitlist: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/waitlist/${q ? `?${q}` : ''}`);
  },

  // Security & Audit Logs
  getAdminSecurityLogs: () => apiRequest('/admin/security/logs/'),
  blockAdminIP: (payload) =>
    apiRequest('/admin/security/block-ip/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  unblockAdminIP: (ip) =>
    apiRequest('/admin/security/unblock-ip/', {
      method: 'POST',
      body: JSON.stringify({ ip }),
    }),
  getAdminAuditLogs: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return apiRequest(`/admin/audit-logs/${q ? `?${q}` : ''}`);
  },

  // Staff Management
  getAdminStaff: () => apiRequest('/admin/staff/'),
  createAdminStaff: (payload) =>
    apiRequest('/admin/staff/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAdminStaff: (id, payload) =>
    apiRequest(`/admin/staff/${id}/`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteAdminStaff: (id) =>
    apiRequest(`/admin/staff/${id}/`, {
      method: 'DELETE',
    }),
};
