// Public search excerpts only. Never pass subscription settings, raw feeds or company archives.
import {readFileSync} from 'node:fs'
import {createPublicKey, createCipheriv, publicEncrypt, randomBytes, constants} from 'node:crypto'

export function seal(entries,spki){
  const key=createPublicKey({key:Buffer.from(spki,'base64'),format:'der',type:'spki'})
  if(key.asymmetricKeyType!=='rsa'||key.asymmetricKeyDetails.modulusLength!==3072)throw Error('Invalid receiver')
  return Object.fromEntries(Object.entries(entries).map(([id,{text,at}])=>{
    const aes=randomBytes(32), iv=randomBytes(12)
    const cipher=createCipheriv('aes-256-gcm',aes,iv)
    cipher.setAAD(Buffer.from(id+'|'+at))
    const data=Buffer.concat([cipher.update(text,'utf8'),cipher.final(),cipher.getAuthTag()])
    const wrapped=publicEncrypt({key,padding:constants.RSA_PKCS1_OAEP_PADDING,oaepHash:'sha256'},aes)
    return [id,{at,box:Buffer.concat([wrapped,iv,data]).toString('base64')}]
  }))
}
const {entries,receiver}=JSON.parse(readFileSync(0,'utf8'))
process.stdout.write(JSON.stringify(seal(entries,receiver)))
