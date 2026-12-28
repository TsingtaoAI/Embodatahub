import { ref } from 'vue'
import { uploadDataset, uploadFolder, type DatasetUploadProvenance } from '../api'

export function useDatasetUpload(onUploaded: (path: string) => void) {
  const uploading = ref(false)
  const progress = ref(0)
  const fileName = ref('')
  const error = ref<string | null>(null)

  async function upload(
    files: FileList,
    folder: boolean,
    provenance: DatasetUploadProvenance,
  ) {
    if (files.length === 0 || uploading.value) return
    const entries = [...files]
    const name = folder ? entries[0].webkitRelativePath?.split('/')[0] || 'dataset' : entries[0].name
    uploading.value = true
    progress.value = 0
    error.value = null
    fileName.value = name

    try {
      const updateProgress = (value: number) => {
        progress.value = value
      }
      const result = folder
        ? await uploadFolder(entries, name, provenance, updateProgress)
        : await uploadDataset(entries[0], provenance, updateProgress)
      progress.value = 100
      onUploaded(result.path)
    } catch (error_) {
      error.value = error_ instanceof Error ? error_.message : String(error_)
    } finally {
      uploading.value = false
    }
  }

  return { uploading, progress, fileName, error, upload }
}
