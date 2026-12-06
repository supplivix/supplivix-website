import React, { useState, useEffect, useCallback } from 'react';
import Button from '../../components/ui/Button';
import Icon from '../../components/ui/Icon';
import { useToast } from '../../components/ui/Toast';
import { api } from '../../services/api';

export default function ProductQRPanel({ product, compact = false }) {
  const { showToast } = useToast();
  const [previewUrl, setPreviewUrl] = useState('');
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const [reloadNonce, setReloadNonce] = useState(0);
  const [downloadingFormat, setDownloadingFormat] = useState('');
  const [labelSize, setLabelSize] = useState('medium');
  const [includeLabelLogo, setIncludeLabelLogo] = useState(false);
  const [downloadingLabelFormat, setDownloadingLabelFormat] = useState('');
  const [copied, setCopied] = useState(false);

  const productId = product?.id;
  const qrCodeId = product?.qr_code_id || '';
  const qrUrl =
    product?.qr_url ||
    (qrCodeId && typeof window !== 'undefined' ? `${window.location.origin}/qr/${qrCodeId}` : '');

  useEffect(() => {
    if (!productId) return undefined;
    let active = true;
    let createdObjectUrl = '';

    setLoadingPreview(true);
    setPreviewError('');
    setPreviewUrl('');

    api
      .getProductQRBlob(productId, { format: 'png', size: 512 })
      .then(({ blob }) => {
        if (!active) return;
        if (blob && typeof window !== 'undefined' && typeof window.URL?.createObjectURL === 'function') {
          createdObjectUrl = window.URL.createObjectURL(blob);
          setPreviewUrl(createdObjectUrl);
        }
      })
      .catch((err) => {
        if (!active) return;
        setPreviewError(err?.message || 'Could not load QR preview.');
      })
      .finally(() => {
        if (active) setLoadingPreview(false);
      });

    return () => {
      active = false;
      if (createdObjectUrl && typeof window !== 'undefined' && typeof window.URL?.revokeObjectURL === 'function') {
        window.URL.revokeObjectURL(createdObjectUrl);
      }
    };
  }, [productId, reloadNonce]);

  const handleDownload = useCallback(
    async (format) => {
      if (!productId) return;
      setDownloadingFormat(format);
      try {
        await api.downloadProductQR(productId, {
          format,
          size: format === 'png' ? 1024 : undefined,
        });
        showToast(`Downloaded ${format.toUpperCase()} QR code for "${product?.name || 'product'}".`);
      } catch (err) {
        showToast(err?.message || `Failed to download ${format.toUpperCase()} QR code.`, 'error');
      } finally {
        setDownloadingFormat('');
      }
    },
    [productId, product?.name, showToast]
  );

  const handleDownloadLabel = useCallback(
    async (format) => {
      if (!productId) return;
      setDownloadingLabelFormat(format);
      try {
        await api.downloadProductQRLabel(productId, {
          size: labelSize,
          format,
          logo: includeLabelLogo,
        });
        showToast(
          `Downloaded ${labelSize} packaging label (${format.toUpperCase()}) for "${product?.name || 'product'}".`
        );
      } catch (err) {
        showToast(err?.message || `Failed to download packaging label (${format.toUpperCase()}).`, 'error');
      } finally {
        setDownloadingLabelFormat('');
      }
    },
    [productId, product?.name, labelSize, includeLabelLogo, showToast]
  );

  const handleCopyUrl = useCallback(async () => {
    if (!qrUrl) {
      showToast('QR link is not available yet.', 'error');
      return;
    }
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(qrUrl);
      } else {
        throw new Error('Clipboard access unavailable.');
      }
      setCopied(true);
      showToast('QR link copied to clipboard.');
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      showToast(err?.message || 'Could not copy QR link.', 'error');
    }
  }, [qrUrl, showToast]);

  if (!productId) return null;

  return (
    <div
      className={`flex flex-col sm:flex-row gap-4 items-center sm:items-start ${
        compact ? 'bg-surface-subtle border border-surface-border rounded-md p-3' : ''
      }`}
    >
      {/* QR Image Preview Box */}
      <div
        className={`${
          compact ? 'w-32 h-32' : 'w-40 h-40 sm:w-44 sm:h-44'
        } flex-shrink-0 bg-white border border-surface-border rounded-md p-2 flex items-center justify-center shadow-solid-sm`}
      >
        {loadingPreview ? (
          <div className="flex flex-col items-center gap-1.5 text-ink-muted text-[11px]">
            <Icon name="spinner" spin className="text-lg text-brand-green" />
            <span>Loading QR...</span>
          </div>
        ) : previewError ? (
          <div className="flex flex-col items-center text-center gap-2 p-2">
            <Icon name="exclamation" className="text-base text-red-600" />
            <span className="text-[10px] text-red-600 leading-tight">{previewError}</span>
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              className="text-[10px] font-bold text-brand-green hover:underline"
            >
              Retry
            </button>
          </div>
        ) : previewUrl ? (
          <img
            src={previewUrl}
            alt={`QR code for ${product.name || 'product'}`}
            className="w-full h-full object-contain"
          />
        ) : (
          <div className="flex flex-col items-center gap-1 text-ink-muted text-[10px]">
            <Icon name="qrcode" className="text-3xl text-brand-ink" />
            <span>QR Ready</span>
          </div>
        )}
      </div>

      {/* Product Info, Encoded URL & Action Buttons */}
      <div className="flex-1 min-w-0 w-full space-y-3 text-center sm:text-left">
        <div>
          <p className="text-sm font-bold text-brand-ink break-words">{product.name}</p>
          <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2 mt-1 text-[11px] text-ink-muted">
            {product.sku && <span className="font-mono">SKU: {product.sku}</span>}
            {qrCodeId && <span className="font-mono">QR ID: {qrCodeId}</span>}
            {typeof product.qr_scan_count === 'number' && (
              <span>Scans: {product.qr_scan_count}</span>
            )}
          </div>
        </div>

        <div>
          <span className="block text-[10px] font-bold uppercase tracking-wider text-ink-muted mb-1">
            Encoded Packaging URL
          </span>
          <code className="block w-full bg-white border border-surface-border rounded-sm px-2.5 py-1.5 text-[11px] font-mono text-brand-ink break-all">
            {qrUrl || 'URL unavailable'}
          </code>
        </div>

        <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2 pt-1">
          <Button
            variant="primary"
            size="sm"
            icon="download"
            loading={downloadingFormat === 'png'}
            disabled={Boolean(downloadingFormat)}
            onClick={() => handleDownload('png')}
            className="text-[11px] w-full sm:w-auto"
          >
            Download PNG
          </Button>
          <Button
            variant="outline"
            size="sm"
            icon="download"
            loading={downloadingFormat === 'svg'}
            disabled={Boolean(downloadingFormat)}
            onClick={() => handleDownload('svg')}
            className="text-[11px] w-full sm:w-auto"
          >
            Download SVG
          </Button>
          <Button
            variant="outline"
            size="sm"
            icon={copied ? 'check' : 'copy'}
            onClick={handleCopyUrl}
            disabled={!qrUrl}
            className="text-[11px] w-full sm:w-auto"
          >
            {copied ? 'Copied' : 'Copy QR Link'}
          </Button>
        </div>

        {/* Print-Ready Packaging Label Section */}
        <div className="pt-3 mt-2 border-t border-surface-border space-y-2.5 text-left">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-brand-ink flex items-center gap-1.5">
              <Icon name="print" className="text-brand-green" />
              <span>Print-Ready Packaging Label</span>
            </span>
            <span className="text-[10px] text-ink-muted">Min 300+ DPI PNG / Vector SVG</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 items-center">
            <div>
              <label
                htmlFor={`label-size-${productId}`}
                className="block text-[10px] font-semibold text-brand-ink mb-1"
              >
                Label Size
              </label>
              <select
                id={`label-size-${productId}`}
                value={labelSize}
                onChange={(e) => setLabelSize(e.target.value)}
                className="w-full bg-white border border-surface-border rounded-sm px-2.5 py-1.5 text-xs text-brand-ink"
              >
                <option value="small">Small (3x3 cm)</option>
                <option value="medium">Medium (5x5 cm)</option>
                <option value="large">Large (8x8 cm)</option>
              </select>
            </div>

            <label className="flex items-center gap-2 text-xs font-medium text-brand-ink cursor-pointer pt-2 sm:pt-4">
              <input
                type="checkbox"
                checked={includeLabelLogo}
                onChange={(e) => setIncludeLabelLogo(e.target.checked)}
                className="h-4 w-4"
              />
              <span>Include Supplivix logo in center of QR</span>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              icon="print"
              loading={downloadingLabelFormat === 'png'}
              disabled={Boolean(downloadingLabelFormat)}
              onClick={() => handleDownloadLabel('png')}
              className="text-[11px] w-full sm:w-auto"
            >
              Download Label PNG
            </Button>
            <Button
              variant="outline"
              size="sm"
              icon="download"
              loading={downloadingLabelFormat === 'svg'}
              disabled={Boolean(downloadingLabelFormat)}
              onClick={() => handleDownloadLabel('svg')}
              className="text-[11px] w-full sm:w-auto"
            >
              Download Label SVG
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
