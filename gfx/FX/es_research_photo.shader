Includes = { "buttonstate.fxh" }

PixelShader = {
	Samplers = {
		MapTexture = {
			Index = 0
			MagFilter = "Linear"
			MinFilter = "Linear"
			MipFilter = "None"
			AddressU = "Clamp"
			AddressV = "Clamp"
		}
	}
}

VertexStruct VS_OUTPUT
{
	float4 vPosition : PDX_POSITION;
	float2 uv : TEXCOORD0;
};

VertexShader = {
	MainCode PhotoVertex
	[[
		VS_OUTPUT main( const VS_INPUT v )
		{
			VS_OUTPUT result;
			result.vPosition = mul( WorldViewProjectionMatrix, float4( v.vPosition.xyz, 1 ) );
			result.uv = v.vTexCoord;
			return result;
		}
	]]
}

PixelShader = {
	MainCode PhotoPixel
	[[
		float4 main( VS_OUTPUT v ) : PDX_COLOR
		{
			// A zero-border, non-tiled panel maps the whole viewport to [0,1].
			// Crop the longer axis of the 2320 x 1441 photo to fill it without distortion.
			float2 pixel = max( abs( float2( ddx( v.uv.x ), ddy( v.uv.y ) ) ), float2( 0.000001, 0.000001 ) );
			float2 texels = pixel * float2( 2320.0, 1441.0 );
			float2 crop = min( texels.x, texels.y ) / texels;
			float2 uv = ( v.uv - 0.5 ) * crop + 0.5;
			float4 photo = tex2D( MapTexture, uv );

			// Darken the perimeter behind the frame and scrollbars.
			float2 edge = min( v.uv, 1.0 - v.uv ) / pixel;
			photo.rgb *= 0.35 + 0.65 * saturate( min( edge.x, edge.y ) / 18.0 );
			return photo * Color;
		}
	]]
}

BlendState BlendState
{
	BlendEnable = yes
	AlphaTest = no
	SourceBlend = "src_alpha"
	DestBlend = "inv_src_alpha"
}

Effect Up      { VertexShader = "PhotoVertex" PixelShader = "PhotoPixel" }
Effect Down    { VertexShader = "PhotoVertex" PixelShader = "PhotoPixel" }
Effect Over    { VertexShader = "PhotoVertex" PixelShader = "PhotoPixel" }
Effect Disable { VertexShader = "PhotoVertex" PixelShader = "PhotoPixel" }
