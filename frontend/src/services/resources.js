import api from './api'

export async function listResource(path, params = {}, signal) {
  const { data } = await api.get(path, { params, signal })
  if (!Array.isArray(data?.items) || !Number.isInteger(data?.total)) {
    throw new Error('Unexpected list response from API.')
  }
  return data
}

export async function getResource(path, signal) {
  const { data } = await api.get(path, { signal })
  return data
}
