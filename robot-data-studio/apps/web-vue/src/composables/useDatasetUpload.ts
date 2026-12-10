import { ref } from 'vue'
import { uploadDataset, uploadFolder } from '../api'

export function useDatasetUpload(onUploaded: (path: string) => void) {
  const uploading = ref(false)
  const progress = ref(0)
  const fileName = ref('')
  const error = ref<string | null>(null)

  async function upload(files: FileList, folder: boolean) {
    if (!files.length || uploading.value) return
    const entries = Array.from(files)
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
        ? await uploadFolder(entries, name, updateProgress)
        : await uploadDataset(entries[0], updateProgress)
      progress.value = 100
      onUploaded(result.path)
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : String(cause)
    } finally {
      uploading.value = false
    }
  }

  return { uploading, progress, fileName, error, upload }
}
